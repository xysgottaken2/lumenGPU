"""Generate synthetic scenes, train on CPU or CUDA, and save best held-out model."""
import argparse,json,time,multiprocessing
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
import numpy as np
import torch
from torch.nn import functional as F
from torch.utils.data import Dataset,DataLoader
from PIL import Image
from model import LNR,apply_residual
from synth import pair

def task(item):
    seed,w,h,spp=item
    return pair(seed,w,h,spp)

def generate(count,start,w,h,spp,workers):
    jobs=[(start+i,w,h,spp) for i in range(count)]
    images=[]
    with ProcessPoolExecutor(max_workers=workers,mp_context=multiprocessing.get_context('spawn')) as ex:
        for i,r in enumerate(ex.map(task,jobs,chunksize=2)):
            images.append(r)
            if (i+1)%64==0:print("Generated",i+1,"/",count,flush=True)
    return tuple(np.stack(z) for z in zip(*images))

class Pairs(Dataset):
    def __init__(self,data,augment=False):self.x,self.y,self.d=data;self.augment=augment
    def __len__(self):return len(self.x)
    def __getitem__(self,i):
        x=torch.from_numpy(self.x[i].copy()).permute(2,0,1).float()/255
        y=torch.from_numpy(self.y[i].copy()).permute(2,0,1).float()/255
        d=torch.from_numpy(self.d[i].copy())[None].float()/255
        if self.augment:
            # Simulate imperfect relative neural depth, not perfect engine buffers.
            if torch.rand(())<.7:
                d=F.interpolate(F.avg_pool2d(d[None],4),size=d.shape[-2:],mode="bilinear",align_corners=False)[0]
                d=(d*(.8+.4*torch.rand(()))+.03*torch.randn_like(d)).clamp(0,1)
            if torch.rand(())<.12:d.zero_()
            if torch.rand(())<.5:x=x.flip(-1);y=y.flip(-1);d=d.flip(-1)
        return torch.cat((x,d)),y

def evaluate(model,loader,device,out=None):
    model.eval();err=base=0.;n=0;examples=[]
    with torch.inference_mode():
        for x,y in loader:
            x,y=x.to(device),y.to(device)
            pred=apply_residual(x[:,:3],model(x))
            err+=(pred-y).abs().sum().item();base+=(x[:,:3]-y).abs().sum().item();n+=y.numel()
            if len(examples)<6:
                for i in range(min(6-len(examples),len(x))):
                    examples.append(torch.cat((x[i,:3],pred[i],y[i]),2).cpu())
    if out and examples:
        img=torch.cat(examples,1).permute(1,2,0).numpy()
        Image.fromarray(np.uint8(np.clip(img*255,0,255))).save(out)
    return err/n,base/n

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--pairs",type=int,default=768);p.add_argument("--val",type=int,default=64)
    p.add_argument("--spp",type=int,default=8);p.add_argument("--epochs",type=int,default=12)
    p.add_argument("--width",type=int,default=128);p.add_argument("--height",type=int,default=80)
    p.add_argument("--workers",type=int,default=2);p.add_argument("--device",default="cpu")
    p.add_argument("--out",type=Path,default=Path("lnr/output"));p.add_argument("--resume",type=Path)
    args=p.parse_args()
    if min(args.pairs,args.val,args.spp,args.epochs,args.workers)<1 or min(args.width,args.height)<16 or args.width%8 or args.height%8:p.error("positive counts, dimensions divisible by 8")
    torch.set_num_threads(min(4,max(1,args.workers)));torch.manual_seed(42)
    args.out.mkdir(parents=True,exist_ok=True)
    start=time.monotonic()
    # Distinct scene seeds; train images never reused in validation.
    train=generate(args.pairs,0,args.width,args.height,args.spp,args.workers)
    val=generate(args.val,900000,args.width,args.height,max(16,args.spp),args.workers)
    tr=DataLoader(Pairs(train,True),batch_size=8,shuffle=True,num_workers=0)
    va=DataLoader(Pairs(val),batch_size=8,num_workers=0)
    model=LNR().to(args.device)
    opt=torch.optim.AdamW(model.parameters(),lr=.001,weight_decay=1e-4)
    if args.resume:
        ck=torch.load(args.resume,map_location="cpu",weights_only=True)
        model.load_state_dict(ck["model"])
    best=float("inf");history=[]
    for epoch in range(args.epochs):
        model.train();total=0.
        for x,y in tr:
            x,y=x.to(args.device),y.to(args.device)
            pred=apply_residual(x[:,:3],model(x))
            loss=F.l1_loss(pred,y)+.12*F.l1_loss(pred[:,:,:,1:]-pred[:,:,:,:-1],y[:,:,:,1:]-y[:,:,:,:-1])
            if not torch.isfinite(loss):raise RuntimeError("non-finite loss")
            opt.zero_grad(set_to_none=True);loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(),1.)
            opt.step();total+=loss.item()
        err,base=evaluate(model,va,args.device)
        row=dict(epoch=epoch+1,loss=total/len(tr),validation_mae=err,unmodified_mae=base)
        history.append(row);print(json.dumps(row),flush=True)
        if err<best:
            best=err
            torch.save(dict(model={k:v.detach().cpu() for k,v in model.state_dict().items()},version=1),args.out/"lnr.pt")
    ck=torch.load(args.out/"lnr.pt",map_location="cpu",weights_only=True)
    model.load_state_dict(ck["model"])
    err,base=evaluate(model,va,args.device,args.out/"validation.png")
    report=dict(version=1,pairs=args.pairs,validation_pairs=args.val,spp=args.spp,
                epochs=args.epochs,width=args.width,height=args.height,
                parameters=sum(p.numel() for p in model.parameters()),validation_mae=err,
                unmodified_mae=base,beats_baseline=err<base,seconds=time.monotonic()-start,history=history)
    (args.out/"metrics.json").write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2),flush=True)
    if not np.isfinite(err):raise RuntimeError("invalid validation")
if __name__=="__main__":main()
