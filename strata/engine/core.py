"""Engine facade: construction and active-texture-set state. Behaviour lives in the mixins listed in the class bases."""
from __future__ import annotations

import moderngl
import numpy as np
from ..bake.baker import Baker, BakeSet
from ..stack.compositor import Compositor
from ..render.gpu import GPU, GPUMesh
from ..stack.layers import Brush, Layer
from ..geometry.mesh import Mesh
from ..paint.painter import Painter, Stroke
from ..render.renderer import Camera, Renderer
from ..project.resources import Resources
from ..core.color import ColorPipeline
from ..project.journal import Journal
from .common import UNDO_LIMIT, TextureSet
from .channels import ChannelsMixin
from .edits import EditMixin
from .lifecycle import LifecycleMixin
from .bake import BakeMixin
from .tree import TreeMixin
from .history import HistoryMixin
from .layerops import LayerOpsMixin
from .view import ViewMixin
from .stroke import StrokeMixin
from .authoring import AuthoringMixin
from .persistence import PersistenceMixin
from .resources import ResourcesMixin


class Engine(ChannelsMixin, EditMixin, LifecycleMixin, BakeMixin, TreeMixin, HistoryMixin, LayerOpsMixin, ViewMixin, StrokeMixin, AuthoringMixin, PersistenceMixin, ResourcesMixin):
    def __init__(self, ctx: moderngl.Context):
        self.ctx = ctx
        self.gpu = GPU(ctx)
        self.color = ColorPipeline()
        self.resources = Resources(self.gpu, self.color)
        self.baker = Baker(self.gpu)
        self.painter = Painter(self.gpu, self.resources)
        self.renderer = Renderer(self.gpu)
        self.camera = Camera()
        self.brush = Brush()
        self.mesh: Mesh | None = None
        self.gm: GPUMesh | None = None
        self.sets: list[TextureSet] = []
        self.active = 0
        self.normal_strength = 1.0
        self.undo_stack, self.redo_stack = [], []
        self.history_limit = UNDO_LIMIT
        self.history_budget_bytes = 1536 * 1024 ** 2
        self.memory_notice = ""
        self.journal = Journal()
        self._stroke: Stroke | None = None
        self._tile_stroke = None
        self._stroke_layer = None
        self.view_size = (1, 1)
        self._vp = np.eye(4)
        self._last_pick = None
        self.clone_source = None          # screen px of the clone source
        self.clone_offset = None
        self.clone_uv_source = self.clone_uv_offset = None
        self.quick_mask_enabled = False
        self.high_meshes = {}             # path -> high-poly Mesh (in this project's space)
        self._high_hashes = {}
        self.last_replay = None           # substance.apply.ReplayStats of the last Painter import
        self.import_state = None
        self.import_reports = []
        self.export_settings = {}
        self._edit_serial = 0             # bumped by every undoable edit (paint, masks, layer tree)
        self._serial_counter = 0
        self._saved_serial = 0
        self._saved_sig = None            # project fingerprint at the last new / open / save
        self.project_path = None
        self.reimport_checkpoint = None
        self.project_resources = []
        self.project_diagnostics = []
        self._project_tempdir = None
        self._edit_transaction = None
        self._edit_before_serial = 0

    @property
    def ts(self) -> TextureSet | None:
        return self.sets[self.active] if 0 <= self.active < len(self.sets) else None

    @property
    def layers(self) -> list[Layer]:
        return self.ts.layers if self.ts else []

    @layers.setter
    def layers(self, value: list[Layer]) -> None:
        if self.ts:
            self.ts.layers = value

    @property
    def selected(self) -> int:
        return self.ts.selected if self.ts else -1

    @selected.setter
    def selected(self, value: int) -> None:
        if self.ts:
            self.ts.selected = int(value)
            self.ts.focus = None

    @property
    def comp(self) -> Compositor | None:
        return self.ts.comp if self.ts else None

    @property
    def bakes(self) -> BakeSet | None:
        return self.ts.bakes if self.ts else None

    @property
    def res(self) -> int:
        return self.ts.res if self.ts else 2048

    @property
    def dirty(self) -> bool:
        return any(t.dirty or t.paint_dirty for t in self.sets)

    @dirty.setter
    def dirty(self, value: bool) -> None:
        for t in self.sets:
            t.dirty = bool(value)

    def set_active(self, idx: int) -> None:
        self.commit_edit()
        if 0 <= idx < len(self.sets):
            if idx != self.active:
                self._finish_stroke()
                self.clone_uv_source = self.clone_uv_offset = None
            self.active = idx

    # ------------------------------------------------------------------ editable document properties
    @property
    def edit_active(self) -> bool:
        return self._edit_transaction is not None
