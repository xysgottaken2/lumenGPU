"""Generate synthetic scenes, train on CPU or CUDA, and save best held-out model."""
import argparse,json,time,multiprocessing
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
import numpy as np
import torch
from torch.nn import functional as F
from torch.utils.data import Dataset,DataLoader,Subset
from PIL import Image
from model import LNR,apply_residual,normalize_depth
from synth import pair,scene_for

def task(item):
    seed,w,h,spp=item
    return pair(seed,w,h,spp,components=True)

def generate(count,start,w,h,spp,workers):
    jobs=[(start+i,w,h,spp) for i in range(count)]
    images=[]
    with ProcessPoolExecutor(max_workers=workers,mp_context=multiprocessing.get_context('spawn')) as ex:
        for i,r in enumerate(ex.map(task,jobs,chunksize=2)):
            images.append(r)
            if (i+1)%64==0:print("Generated",i+1,"/",count,flush=True)
    return tuple(np.stack(z) for z in zip(*images))

def mix_neural_depth(train,val,count):
    """Use the same public pretrained depth estimator as runtime on a subset.
    On download/inference failure keep the original proxy dataset, report why."""
    info=dict(requested=count,train_used=0,validation_used=0,error=None)
    if count<=0:return train,val,info
    try:
        from transformers import AutoImageProcessor,AutoModelForDepthEstimation
        model_id="depth-anything/Depth-Anything-V2-Small-hf"
        processor=AutoImageProcessor.from_pretrained(model_id,trust_remote_code=False)
        net=AutoModelForDepthEstimation.from_pretrained(model_id,use_safetensors=True,trust_remote_code=False).eval()
        def predict(data,idx):
            dep=data[2].copy()
            h,w=dep.shape[-2:]
            dims=dict(height=max(56,round(280*h/max(h,w)/14)*14),
                      width=max(56,round(280*w/max(h,w)/14)*14))
            for start in range(0,len(idx),4):
                ids=idx[start:start+4]
                x=processor(images=[data[0][i] for i in ids],size=dims,
                    keep_aspect_ratio=False,return_tensors="pt")
                with torch.inference_mode():
                    d=net(**x).predicted_depth
                    d=F.interpolate(d.float().unsqueeze(1),size=(h,w),mode="bilinear",align_corners=False)[:,0].numpy()
                for i,depth in zip(ids,d):
                    if not np.isfinite(depth).all() or np.ptp(depth)<1e-6:raise ValueError("invalid neural depth")
                    dep[i]=np.uint8(np.rint(normalize_depth(depth)*255))
            return (data[0],data[1],dep,data[3])
        idx=np.random.default_rng(123).choice(len(train[0]),min(count,len(train[0])),replace=False)
        new_train=predict(train,idx)
        new_val=predict(val,np.arange(len(val[0])))
        info.update(train_used=len(idx),validation_used=len(val[0]))
        print("Neural depth applied:",info,flush=True)
        return new_train,new_val,info
    except Exception as e:
        info["error"]=str(e)
        print("WARNING: neural depth unavailable; using proxy depth:",e,flush=True)
        return train,val,info

class Pairs(Dataset):
    def __init__(self,data,augment=False):self.x,self.y,self.d,self.parts=data;self.augment=augment
    def __len__(self):return len(self.x)
    def __getitem__(self,i):
        x=torch.from_numpy(self.x[i].copy()).permute(2,0,1).float()/255
        y=torch.from_numpy(self.y[i].copy()).permute(2,0,1).float()/255
        d=torch.from_numpy(self.d[i].copy())[None].float()/255
        parts=torch.from_numpy(self.parts[i].copy()).permute(2,0,1).float().reshape(3,3,*d.shape[-2:])/4096.
        if self.augment:
            # Simulate imperfect relative neural depth, not perfect engine buffers.
            if torch.rand(())<.7:
                d=F.interpolate(F.avg_pool2d(d[None],4),size=d.shape[-2:],mode="bilinear",align_corners=False)[0]
                d=(d*(.8+.4*torch.rand(()))+.03*torch.randn_like(d)).clamp(0,1)
            if torch.rand(())<.12:d.zero_()
            if torch.rand(())<.5:x=x.flip(-1);y=y.flip(-1);d=d.flip(-1);parts=parts.flip(-1)
        return torch.cat((x,d)),y,parts

def chroma(t):
    return t-t.mean(1,keepdim=True)

def local(t):
    return t-t.mean((2,3),keepdim=True)

def training_loss(x,pred,y):
    residual=y-x
    error=pred-y
    # Prioritize locations where actual light transport changes the source.
    importance=1+3*local(residual).abs().mean(1,keepdim=True).detach().clamp(0,.35)
    weighted=(error.abs()*importance).mean()
    spatial=local(error).abs().mean()
    color=local(chroma(error)).abs().mean()
    dx=error[:,:,:,1:]-error[:,:,:,:-1]
    dy=error[:,:,1:,:]-error[:,:,:-1,:]
    return weighted+.65*spatial+.45*color+.15*(dx.abs().mean()+dy.abs().mean())

def component_loss(pred,truth,src=None):
    # Balance active corrections and unchanged regions per head, rather than
    # letting millions of near-zero targets dominate sparse colored lighting.
    error=pred-truth
    active=(truth.abs()>.025).to(error.dtype)
    inactive=1-active
    axes=(0,2,3,4)
    a=(error.abs()*active).sum(axes)/active.sum(axes).clamp_min(1)
    b=(error.abs()*inactive).sum(axes)/inactive.sum(axes).clamp_min(1)
    spatial=(error-error.mean((-2,-1),keepdim=True)).abs().mean(axes)
    weight=error.new_tensor([.65,1.,2.])
    loss=((a+.8*b+.5*spatial)*weight).sum()/weight.sum()
    if src is not None:
        neutral=(src.amax(1,keepdim=True)-src.amin(1,keepdim=True)<.15).to(error.dtype)
        target=truth[:,2]
        mask=neutral*(target.abs()>.025)
        receiver=((pred[:,2]-target).abs()*mask).sum()/mask.sum().clamp_min(1)
        loss=loss+.8*receiver
    return loss

def evaluate(model,loader,device,out=None):
    model.eval();err=base=oracle=spatial=spatial_base=color=color_base=0.;n=0;examples=[];panels=[]
    ce=torch.zeros(3,dtype=torch.float64);cb=ce.clone();active_err=ce.clone();active_base=ce.clone();active_count=ce.clone()
    receiver_err=receiver_base=receiver_count=receiver_false=receiver_inactive=0.
    with torch.inference_mode():
        for x,y,parts in loader:
            x,y,parts=x.to(device),y.to(device),parts.to(device)
            heads=model.components(x)
            pred=apply_residual(x[:,:3],heads.sum(1))
            src=x[:,:3]
            # Oracle per-image global RGB correction: impossible to know at runtime,
            # but a useful brightness/tint-only benchmark.
            flat=(src+(y-src).mean((2,3),keepdim=True)).clamp(0,1)
            err+=(pred-y).abs().sum().item();base+=(src-y).abs().sum().item()
            oracle+=(flat-y).abs().sum().item()
            spatial+=local(pred-y).abs().sum().item();spatial_base+=local(src-y).abs().sum().item()
            color+=local(chroma(pred-y)).abs().sum().item();color_base+=local(chroma(src-y)).abs().sum().item()
            n+=y.numel()
            ae=(heads-parts).abs();mask=parts.abs()>.05
            ce+=ae.sum((0,2,3,4)).double().cpu();cb+=parts.abs().sum((0,2,3,4)).double().cpu()
            active_err+=(ae*mask).sum((0,2,3,4)).double().cpu()
            active_base+=(parts.abs()*mask).sum((0,2,3,4)).double().cpu()
            active_count+=mask.sum((0,2,3,4)).double().cpu()
            neutral=(src.amax(1,keepdim=True)-src.amin(1,keepdim=True)<.15)
            rmask=neutral&(parts[:,2].abs()>.025)
            quiet=neutral&(parts[:,2].abs()<=.025)
            receiver_err+=((heads[:,2]-parts[:,2]).abs()*rmask).sum().item()
            receiver_base+=(parts[:,2].abs()*rmask).sum().item()
            receiver_count+=rmask.sum().item()
            receiver_false+=(heads[:,2].abs()*quiet).sum().item()
            receiver_inactive+=quiet.sum().item()
            if len(examples)<6:
                for i in range(min(6-len(examples),len(x))):
                    examples.append(torch.cat((x[i,:3],pred[i],y[i]),2).cpu())
                    panels.append(torch.cat([(.5+2*z).clamp(0,1) for j in range(3) for z in (heads[i,j],parts[i,j])],2).cpu())
    if out and examples:
        img=torch.cat(examples,1).permute(1,2,0).numpy()
        Image.fromarray(np.uint8(np.clip(img*255,0,255))).save(out)
        atlas=torch.cat(panels,1).permute(1,2,0).numpy()
        Image.fromarray(np.uint8(np.clip(atlas*255,0,255))).save(Path(out).with_name("components.png" if Path(out).name=="validation.png" else "emissive_components.png"))
    names=("direct","gi_luminance","gi_chroma")
    component_metrics={name:dict(mae=float(ce[j]/n),zero_mae=float(cb[j]/n),
        active_mae=float(active_err[j]/max(1.,active_count[j])),
        active_zero_mae=float(active_base[j]/max(1.,active_count[j])),
        active_count=int(active_count[j])) for j,name in enumerate(names)}
    rec=receiver_err/max(1.,receiver_count)
    rec_zero=receiver_base/max(1.,receiver_count)
    rec_false=receiver_false/max(1.,receiver_inactive)
    return dict(component_metrics=component_metrics,receiver_chroma_mae=rec,
                receiver_chroma_zero_mae=rec_zero,receiver_active_count=int(receiver_count),
                receiver_inactive_prediction_mae=rec_false,
                validation_mae=err/n,unmodified_mae=base/n,oracle_global_rgb_mae=oracle/n,
                spatial_mae=spatial/n,unmodified_spatial_mae=spatial_base/n,
                spatial_chroma_mae=color/n,unmodified_spatial_chroma_mae=color_base/n,
                score=(.65*err+1.6*spatial+1.0*color+float(ce.mean())*.65)/n+1.5*rec+.7*rec_false)

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--pairs",type=int,default=1024);p.add_argument("--val",type=int,default=128)
    p.add_argument("--spp",type=int,default=32);p.add_argument("--epochs",type=int,default=16)
    p.add_argument("--width",type=int,default=160);p.add_argument("--height",type=int,default=96)
    p.add_argument("--workers",type=int,default=4);p.add_argument("--batch",type=int,default=8);p.add_argument("--device",default="cpu")
    p.add_argument("--seed-start",type=int,default=0)
    p.add_argument("--lr",type=float,default=.001)
    p.add_argument("--neural-depth-pairs",type=int,default=0)
    p.add_argument("--budget-minutes",type=float,default=200.)
    p.add_argument("--out",type=Path,default=Path("lnr/output"));p.add_argument("--resume",type=Path)
    args=p.parse_args()
    if min(args.pairs,args.val,args.spp,args.epochs,args.workers,args.batch)<1 or min(args.width,args.height)<16 or args.width%8 or args.height%8:p.error("positive counts, dimensions divisible by 8")
    torch.set_num_threads(min(4,max(1,args.workers)));torch.manual_seed(42+args.seed_start)
    args.out.mkdir(parents=True,exist_ok=True)
    start=time.monotonic()
    # Distinct scene seeds; train images never reused in validation.
    train=generate(args.pairs,args.seed_start,args.width,args.height,args.spp,args.workers)
    val=generate(args.val,900000,args.width,args.height,max(64,args.spp),args.workers)
    train,val,depth_info=mix_neural_depth(train,val,args.neural_depth_pairs)
    tr=DataLoader(Pairs(train,True),batch_size=args.batch,shuffle=True,num_workers=0)
    va=DataLoader(Pairs(val),batch_size=args.batch,num_workers=0)
    model=LNR().to(args.device)
    opt=torch.optim.AdamW(model.parameters(),lr=args.lr,weight_decay=1e-4)
    best=float("inf");history=[];best_epoch=0;initial_metrics=None
    if args.resume:
        ck=torch.load(args.resume,map_location="cpu",weights_only=True)
        if ck.get("version")!=4:raise ValueError("Only V0.4 checkpoints can be resumed")
        model.load_state_dict(ck["model"])
        initial_metrics=evaluate(model,va,args.device)
        best=initial_metrics["score"]
        torch.save(dict(model={k:v.detach().cpu() for k,v in model.state_dict().items()},version=4),args.out/"lnr.pt")
        print("Resume checkpoint score:",best,flush=True)
    scheduler=torch.optim.lr_scheduler.CosineAnnealingLR(opt,T_max=args.epochs,eta_min=min(.00008,args.lr*.1))
    for epoch in range(args.epochs):
        model.train();total=0.
        for x,y,parts in tr:
            x,y,parts=x.to(args.device),y.to(args.device),parts.to(args.device)
            heads=model.components(x)
            pred=apply_residual(x[:,:3],heads.sum(1))
            loss=.65*training_loss(x[:,:3],pred,y)+2.5*component_loss(heads,parts,x[:,:3])
            if not torch.isfinite(loss):raise RuntimeError("non-finite loss")
            opt.zero_grad(set_to_none=True);loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(),1.)
            opt.step();total+=loss.item()
        metrics=evaluate(model,va,args.device)
        row=dict(epoch=epoch+1,loss=total/len(tr),**metrics)
        history.append(row);print(json.dumps(row),flush=True)
        if metrics["score"]<best:
            best=metrics["score"];best_epoch=epoch+1
            torch.save(dict(model={k:v.detach().cpu() for k,v in model.state_dict().items()},version=4),args.out/"lnr.pt")
        scheduler.step()
        if time.monotonic()-start>=args.budget_minutes*60:
            print("Training time budget reached; packaging best completed epoch",flush=True)
            break
    ck=torch.load(args.out/"lnr.pt",map_location="cpu",weights_only=True)
    model.load_state_dict(ck["model"])
    metrics=evaluate(model,va,args.device,args.out/"validation.png")
    emissive_ids=[i for i in range(args.val) if scene_for(900000+i)["mode"]==4]
    emissive_metrics=None
    if emissive_ids:
        subset=DataLoader(Subset(va.dataset,emissive_ids),batch_size=args.batch,shuffle=False,num_workers=0)
        emissive_metrics=evaluate(model,subset,args.device,args.out/"emissive_validation.png")
    report=dict(version=4,seed_start=args.seed_start,best_epoch=best_epoch,
                resumed=bool(args.resume),initial_metrics=initial_metrics,
                emissive_scene_count=len(emissive_ids),emissive_metrics=emissive_metrics,
                neural_depth=depth_info,pairs=args.pairs,validation_pairs=args.val,spp=args.spp,
                epochs=len(history),requested_epochs=args.epochs,width=args.width,height=args.height,
                parameters=sum(p.numel() for p in model.parameters()),**metrics,beats_baseline=metrics["validation_mae"]<metrics["unmodified_mae"],
                beats_global_rgb=metrics["validation_mae"]<metrics["oracle_global_rgb_mae"],
                improves_spatial=metrics["spatial_mae"]<metrics["unmodified_spatial_mae"],
                improves_gi_chroma=metrics['component_metrics']['gi_chroma']['active_mae']<metrics['component_metrics']['gi_chroma']['active_zero_mae'],
                improves_receivers=metrics['receiver_active_count']>0 and metrics['receiver_chroma_mae']<metrics['receiver_chroma_zero_mae'],
                seconds=time.monotonic()-start,history=history)
    (args.out/"metrics.json").write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2),flush=True)
    if not np.isfinite(metrics["score"]):raise RuntimeError("invalid validation")
if __name__=="__main__":main()
