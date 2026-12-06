"""Panda3D game engine (BSD-3) hosted inside Axiom's own Qt windows.

One engine per process renders every 3D game view into an off-screen GPU buffer; each frame is
copied into a QImage and painted by the Qt widget. This keeps the engine inside Axiom's screens
(docks, overlays and the assistant panel still draw on top), avoids native-window reparenting,
and works the same in tests (Mesa llvmpipe through EGL) as on the reference PC (NVIDIA through
OpenGL). Cost: one GPU-to-RAM copy per frame (about 2 to 4 ms at 1080p on a desktop GPU).

Display order: pandagl (normal Windows/Linux desktop), then p3headlessgl (EGL, no display),
then p3tinydisplay (software, no shaders or shadows).
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # normals
from typing import Any  # generic values

_HOST: "EngineHost | None" = None  # the one engine in this process
_ERROR = ""  # why the engine could not start (shown in the view)


def available() -> bool:  # is Panda3D installed
    try:  # optional at import time
        import panda3d.core  # noqa: F401  # engine core
        return True  # found
    except Exception:  # missing
        return False  # not installed


def host() -> "EngineHost | None":  # the engine, started on first use; None (with error()) when it cannot start
    global _HOST, _ERROR  # module state
    if _HOST is None and not _ERROR:  # first call
        try:  # start it
            _HOST = EngineHost()  # engine
        except Exception as exc:  # no GPU driver, no display library...
            _ERROR = f"3D engine could not start: {exc}"  # remember why
    return _HOST  # engine or None


def error() -> str:  # why host() returned None
    return _ERROR  # text


class EngineHost:  # Panda3D ShowBase without a visible window
    """Owns the graphics pipe and makes off-screen views."""  # class purpose

    def __init__(self) -> None:  # start Panda3D
        import os  # paths
        import panda3d  # package folder (holds the display plugins, also inside the frozen app)
        from panda3d.core import Filename, loadPrcFileData  # configuration
        plugins = Filename.fromOsSpecific(os.path.dirname(panda3d.__file__)).getFullpath()  # Panda-style path (forward slashes, works with spaces)
        loadPrcFileData("axiom", "\n".join([  # settings for an embedded engine
            f"plugin-path {plugins}",  # where pandagl and the other plugins are (also inside the frozen app)
            "window-type offscreen",  # no window of its own
            "load-display pandagl",  # GPU OpenGL first
            "aux-display p3headlessgl",  # EGL when there is no display (CI, remote sessions)
            "aux-display p3tinydisplay",  # software last
            "audio-library-name null",  # no sound
            "sync-video false",  # Qt paces the frames
            "win-size 16 16",  # tiny host buffer; views make their own
            "notify-level warning",  # quiet
            "default-directnotify-level warning",  # quiet
            "framebuffer-srgb false",  # plain colours
            "textures-power-2 none",  # any size
            "gl-coordinate-system default",  # Panda's z-up
        ]))  # end settings
        from direct.showbase.ShowBase import ShowBase  # engine base
        self.base = ShowBase(windowType="offscreen")  # off-screen host
        gsg = self.base.win.getGsg()  # graphics state
        self.renderer = f"{gsg.getDriverRenderer()} ({gsg.getDriverVendor()}, OpenGL {gsg.getDriverVersion()})"  # driver line for the status
        self.shaders = bool(gsg.getSupportsBasicShaders())  # per-pixel lighting possible
        self.shadows = self.shaders and bool(gsg.getSupportsShadowFilter())  # shadow maps possible
        self.software = "llvmpipe" in self.renderer.lower() or "tinydisplay" in self.base.pipe.getType().getName().lower()  # CPU rendering

    def make_view(self, root: Any, width: int, height: int, multisample: bool = True) -> "OffscreenView":  # a camera + buffer looking at a scene root
        return OffscreenView(self, root, width, height, multisample)  # view

    def render(self) -> None:  # draw every view once
        self.base.graphicsEngine.renderFrame()  # all buffers
        self.base.graphicsEngine.syncFrame()  # wait for the GPU so the RAM copies are complete


class OffscreenView:  # one camera rendering into a texture copied to RAM
    def __init__(self, eng: EngineHost, root: Any, width: int, height: int, multisample: bool) -> None:  # build
        from panda3d.core import Camera, NodePath, PerspectiveLens  # camera classes
        self.eng = eng  # engine
        self.root = root  # scene graph shown
        self.lens = PerspectiveLens()  # perspective
        self.lens.setNearFar(0.05, 500.0)  # clip planes (m)
        self.cam = NodePath(Camera("axiom_cam", self.lens))  # camera node
        self.cam.reparentTo(root)  # in the scene
        self.buffer = None  # off-screen buffer
        self.tex = None  # copied texture
        self.multisample = multisample  # anti-aliasing wanted
        self.size = (0, 0)  # buffer size
        self.resize(width, height)  # make the buffer

    def resize(self, width: int, height: int) -> None:  # new buffer when the widget size changes
        from panda3d.core import FrameBufferProperties, GraphicsOutput, GraphicsPipe, Texture, WindowProperties  # buffer classes
        width, height = max(16, int(width)), max(16, int(height))  # at least a few pixels
        if (width, height) == self.size and self.buffer is not None:  # unchanged
            return  # keep
        self.close()  # old buffer goes
        fb = FrameBufferProperties()  # what the buffer needs
        fb.setRgbColor(True)  # colour
        fb.setRgbaBits(8, 8, 8, 8)  # 8 bits each
        fb.setDepthBits(24)  # depth test
        if self.multisample and not self.eng.software:  # 4x anti-aliasing on a real GPU
            fb.setMultisamples(4)  # smoother edges
        b = self.eng.base  # ShowBase
        self.buffer = b.graphicsEngine.makeOutput(b.pipe, "axiom_view", -2, fb, WindowProperties.size(width, height),  # off-screen buffer
                                                  GraphicsPipe.BFRefuseWindow | GraphicsPipe.BFFbPropsOptional, b.win.getGsg(), b.win)  # shares the host's GPU context
        if self.buffer is None:  # driver refused
            raise RuntimeError("the graphics driver refused an off-screen buffer")  # explain
        self.tex = Texture("axiom_view_tex")  # target texture
        self.buffer.addRenderTexture(self.tex, GraphicsOutput.RTMCopyRam)  # copy every frame into RAM
        self.buffer.setClearColor((0.83, 0.86, 0.9, 1.0))  # light sky grey
        dr = self.buffer.makeDisplayRegion()  # whole buffer
        dr.setCamera(self.cam)  # our camera
        self.lens.setAspectRatio(width / height)  # no stretching
        self.size = (width, height)  # remember

    def set_fov(self, fov_y: float) -> None:  # vertical field of view (degrees)
        w, h = self.size  # buffer size
        fov_x = math.degrees(2 * math.atan(math.tan(math.radians(fov_y) / 2) * w / h))  # matching horizontal angle
        self.lens.setFov(fov_x, fov_y)  # set both

    def place(self, eye: tuple[float, float, float], look: tuple[float, float, float]) -> None:  # camera position and aim
        from panda3d.core import Point3, Vec3  # vectors
        self.cam.setPos(Point3(*eye))  # eye
        self.cam.lookAt(Point3(*look), Vec3(0, 0, 1))  # aim, z up

    def image_bytes(self) -> tuple[bytes, int, int] | None:  # last frame as top-down RGBA bytes
        if self.tex is None or not self.tex.hasRamImage():  # nothing yet
            return None  # no picture
        data = bytes(self.tex.getRamImageAs("RGBA"))  # bottom-up rows
        w, h = self.tex.getXSize(), self.tex.getYSize()  # size
        row = w * 4  # bytes per row
        flipped = b"".join(data[i * row:(i + 1) * row] for i in range(h - 1, -1, -1))  # top row first for Qt
        return flipped, w, h  # picture

    def close(self) -> None:  # free the buffer
        if self.buffer is not None:  # exists
            self.eng.base.graphicsEngine.removeWindow(self.buffer)  # gone
            self.buffer = None  # forget
            self.tex = None  # forget


# ---- geometry helpers -------------------------------------------------------

def mesh_node(name: str, faces: list[list[tuple[float, float, float]]], colour: tuple[float, float, float, float], scale: float = 1.0) -> Any:  # GeomNode of flat-shaded convex faces
    from panda3d.core import Geom, GeomNode, GeomTriangles, GeomVertexData, GeomVertexFormat, GeomVertexWriter  # geometry classes
    vdata = GeomVertexData(name, GeomVertexFormat.getV3n3c4(), Geom.UHStatic)  # position, normal, colour
    vw, nw, cw = GeomVertexWriter(vdata, "vertex"), GeomVertexWriter(vdata, "normal"), GeomVertexWriter(vdata, "color")  # writers
    tris = GeomTriangles(Geom.UHStatic)  # index list
    k = 0  # vertex count
    for face in faces:  # each face (counter-clockwise from outside)
        pts = [(p[0] * scale, p[1] * scale, p[2] * scale) for p in face]  # scaled
        nx = ny = nz = 0.0  # Newell normal
        for i, a in enumerate(pts):  # each edge
            b = pts[(i + 1) % len(pts)]  # next corner
            nx += (a[1] - b[1]) * (a[2] + b[2])  # x
            ny += (a[2] - b[2]) * (a[0] + b[0])  # y
            nz += (a[0] - b[0]) * (a[1] + b[1])  # z
        n = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0  # length
        for p in pts:  # corners
            vw.addData3(*p)  # position
            nw.addData3(nx / n, ny / n, nz / n)  # flat normal
            cw.addData4(*colour)  # colour
        for i in range(1, len(pts) - 1):  # fan triangles
            tris.addVertices(k, k + i, k + i + 1)  # one triangle
        k += len(pts)  # next face starts here
    geom = Geom(vdata)  # geometry
    geom.addPrimitive(tris)  # triangles
    node = GeomNode(name)  # node
    node.addGeom(geom)  # attach
    return node  # GeomNode


def unit_cube(name: str = "cube") -> Any:  # 1 x 1 x 1 cube centred on the origin, white (tinted per instance)
    c = [(-.5, -.5, -.5), (.5, -.5, -.5), (.5, .5, -.5), (-.5, .5, -.5), (-.5, -.5, .5), (.5, -.5, .5), (.5, .5, .5), (-.5, .5, .5)]  # corners
    loops = ((3, 2, 1, 0), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7))  # faces
    return mesh_node(name, [[c[i] for i in loop] for loop in loops], (1, 1, 1, 1))  # node


def hex_rgba(colour: str, alpha: float = 1.0) -> tuple[float, float, float, float]:  # "#RRGGBB" -> 0..1 floats
    c = colour.lstrip("#")  # digits
    return (int(c[0:2], 16) / 255.0, int(c[2:4], 16) / 255.0, int(c[4:6], 16) / 255.0, alpha)  # rgba


def checker_texture(name: str, size: int = 256, a: tuple = (0.62, 0.65, 0.68), b: tuple = (0.56, 0.59, 0.62), lines: tuple = (0.48, 0.5, 0.53)) -> Any:  # floor tiles (one texture = one metre square)
    from panda3d.core import PNMImage, SamplerState, Texture  # image classes
    img = PNMImage(size, size, 3)  # RGB
    half = size // 2  # half tile
    for y in range(size):  # rows
        for x in range(size):  # columns
            col = a if (x < half) == (y < half) else b  # checker
            if x in (0, half) or y in (0, half):  # grid line every half metre
                col = lines  # line colour
            img.setXel(x, y, *col)  # pixel
    tex = Texture(name)  # texture
    tex.load(img)  # pixels
    tex.setWrapU(SamplerState.WM_repeat)  # tile
    tex.setWrapV(SamplerState.WM_repeat)  # tile
    tex.setMinfilter(SamplerState.FT_linear_mipmap_linear)  # smooth far away
    tex.setAnisotropicDegree(8)  # sharp at grazing angles
    return tex  # texture


def stripe_texture(name: str, size: int = 64) -> Any:  # belt surface: dark rubber with cleats every 10 cm
    from panda3d.core import PNMImage, SamplerState, Texture  # image classes
    img = PNMImage(size, 8, 3)  # one stripe period along U
    for x in range(size):  # along the belt
        for y in range(8):  # across
            shade = 0.27 if x < size // 8 else 0.16  # cleat then rubber
            img.setXel(x, y, shade, shade, shade + 0.02)  # pixel
    tex = Texture(name)  # texture
    tex.load(img)  # pixels
    tex.setWrapU(SamplerState.WM_repeat)  # repeat
    tex.setWrapV(SamplerState.WM_repeat)  # repeat
    return tex  # texture
