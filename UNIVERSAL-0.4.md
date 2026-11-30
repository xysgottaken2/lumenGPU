# Lumen Universal 0.4 — cooperative game integration preview

## Windows
Build the existing Windows DXR renderer and bridge using Build-Windows.ps1, or download the branch's Windows CI artifact after a successful build. Run LumenUniversal.exe. Only run one bridge and one game exporter at a time. Close previous bridge consoles before switching sources.

### Roblox Studio (unofficial Lumen integration)
Select Roblox Studio (exporter). Install Install_LumenGPU_0.2.lua in Studio in a place you own or have permission to edit, then press Play. The existing Studio bridge provides geometry, camera, textures, materials, lights and the existing rendering features. For authorized Roblox asset access, close the local bridge and use Connect-Roblox.bat instead of starting a second bridge. Roblox Player is a separate, disabled launcher choice pending a supported interface and Roblox clarification. No Roblox Player capture, process memory access, injection, anti-cheat modifications or bypass are included.

### Minecraft Java Edition 1.21.1
1. Use Java 21, Gradle 8.8, Fabric Loader 0.16.14, and Fabric API 0.116.7+1.21.1.
2. From integrations/minecraft run gradle build (or use the Minecraft CI artifact, if successful).
3. Install the remapped lumen-minecraft-0.4.0.jar and Fabric API in the mods folder of the 1.21.1 Fabric profile.
4. Select Minecraft Java (Fabric) in LumenUniversal.exe and launch. Enter a private single-player world (not LAN or a remote server). Press F8 to enable export; press F8 again to stop it. Use Minecraft's own controls. Keep Minecraft focused. The viewer may retain its last snapshot after export is stopped: close it before joining another world.
5. If the bridge fails to bind 127.0.0.1:8765, close other bridge instances.

The initial exporter sends camera updates up to 10 Hz and progressively scans a 25 x 25 x 17 block volume around the player (1000 candidate blocks per client tick). Only exposed opaque full cubes in loaded chunks are exported. Each uses a unit cube and approximate map color; emissive full cubes use block luminance. Sun and clock are approximate. Geometry updates include block changes and player movement, with an asynchronous single in-flight HTTP request to the existing loopback bridge. No game input is sent back. F8 is disabled outside private single-player. No textures, cutout blocks, mobs, fluids, transparent geometry, resource-pack materials, greedy meshing, full-world rendering or vanilla frame replacement yet. Not a general OpenGL capture implementation.

### Existing capture lab
DX11 and Vulkan samples remain unchanged. Vulkan is an app-owned resource transfer/readback prototype, not a general capture layer. DX9/10/12 and OpenGL capture remain planned.

### Verification
Source preview only until the Windows and Fabric builds complete. Real Minecraft, Roblox Studio and RTX 2060 runtime performance are unverified. Existing native shaders, denoisers, frame generation, texture limits and renderer settings are unchanged. For first tests use 1280x720 output at 0.5 render scale, 1 spp and 1 bounce. These are suggested settings, not benchmark results.
