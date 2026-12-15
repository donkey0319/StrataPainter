"""Complete desktop strokes, normalized picks and small channel captures."""
import base64
from contextlib import contextmanager
import io

from PIL import Image

from ..paint.viewinput import UVMapping
from .tools import capture_size


@contextmanager
def view(engine, size):
    ctx = engine.ctx
    old, target, rect = engine.view_size, ctx.fbo, ctx.viewport
    try:
        engine.update_view(*size)
        yield
    finally:
        try:
            engine.update_view(*old)
        finally:
            target.use()
            ctx.viewport = rect


def png(framebuffer, size):
    data = framebuffer.read(viewport=(0, 0, *size), components=3, alignment=1)
    image = Image.frombytes("RGB", size, data).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return base64.b64encode(stream.getvalue()).decode("ascii")


class Painting:
    def __init__(self, engine):
        self.e = engine

    def preview(self, channel="color", size=512, wire=False, zoom=1., pan=(0.,0.)):
        e = self.e
        if type(size) is not int or not 16 <= size <= 4096 or zoom <= 0:
            raise ValueError("Expected size 16..4096 and positive zoom")
        channels = {"color","roughness","metallic","height","opacity","normal","emissive","mask"}
        if channel not in channels and channel not in e.user_channels and channel not in e.ts.bakes.maps():
            raise ValueError("Unknown preview channel")
        if e.ts.tiles is not None:
            raise ValueError("Use viewport or ui.screen for a tiled project")
        ctx = e.ctx
        target, rect = ctx.fbo, ctx.viewport
        fbo = ctx.simple_framebuffer((size, size), components=3)
        try:
            fbo.use()
            fbo.clear()
            e.render_2d((0,0,size,size), channel, zoom, pan, wire=wire)
            return png(fbo, (size, size))
        finally:
            target.use()
            ctx.viewport = rect
            fbo.release()

    def pick(self, x, y, material=False, apply=False):
        if not (0 <= x <= 1 and 0 <= y <= 1):
            raise ValueError("Expected normalized viewport coordinates")
        w, h = capture_size(self.e.view_size)
        with view(self.e, (w,h)):
            pixel = (x*(w-1), (1-y)*(h-1))
            if material or apply:
                return self.e.pick_material(*pixel, apply=apply)
            return self.e.pick_info(*pixel)

    def stroke(self, points, space="view", seed=17, size=None, zoom=1., center=(.5,.5), rotation=0.):
        """[x,y,pressure?] samples with optional null path breaks."""
        if space not in ("view","uv") or not isinstance(points, list) or not 1 <= len(points) <= 100000:
            raise ValueError("Expected 1..100000 samples in view or uv space")
        for point in points:
            if point is None:
                continue
            if (not isinstance(point, list) or len(point) not in (2,3)
                    or not all(type(v) in (int,float) for v in point)
                    or (space == "view" and not all(0 <= v <= 1 for v in point[:2]))
                    or (len(point) == 3 and not 0 <= point[2] <= 1)):
                raise ValueError("Invalid [x,y,pressure?] sample")
        e = self.e
        size = size or capture_size(e.view_size)
        if len(size) != 2 or not all(type(n) is int and 16 <= n <= 8192 for n in size):
            raise ValueError("Invalid stroke viewport")
        w,h = size
        mapping = UVMapping(size, zoom, center, rotation)
        hits = 0
        with view(e, (w,h)):
            try:
                for point in points:
                    if point is None:
                        if hits:
                            e.break_stroke_path()
                        continue
                    x, y = point[:2]
                    pressure = point[2] if len(point) == 3 else 1.
                    if space == "uv":
                        if hits:
                            e.stroke_uv_to([x,y], pressure, mapping)
                        elif not e.begin_uv_stroke([x,y], mapping, pressure, seed):
                            raise ValueError(e.uv_tool_reason() or "Cannot start UV stroke")
                    else:
                        info = e.pick_info(x*(w-1), (1-y)*(h-1))
                        if info is None or info["set"] != e.active:
                            if hits:
                                e.break_stroke_path()
                            continue
                        if hits:
                            e.stroke_to(info["pos"], pressure, info)
                        elif not e.begin_stroke(info["pos"], pressure, info, seed):
                            raise ValueError("Cannot start view stroke")
                    hits += 1
                if not hits:
                    raise ValueError("No samples on the active texture set")
                e.end_stroke()
            except Exception:
                e.cancel_stroke()
                raise
        return hits
