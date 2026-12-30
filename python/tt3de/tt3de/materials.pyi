class MaterialPy: ...

class StaticColorPy(MaterialPy):
    front: bool
    back: bool
    glyph: bool
    front_color: tuple[int, int, int, int]
    back_color: tuple[int, int, int, int]
    glyph_idx: int
    def __init__(
        self,
        front: bool,
        back: bool,
        glyph: bool,
        front_color: tuple[int, int, int, int],
        back_color: tuple[int, int, int, int],
        glyph_idx: int,
    ) -> "StaticColorPy":
        """
        Initialize a StaticColorPy material.
        """
        ...

class ToGlyphMethodPy:
    pass

class ToGlyphMethodPyStatic(ToGlyphMethodPy):
    glyph_idx: int

    def __init__(self, glyph_idx: int) -> "ToGlyphMethodPyStatic": ...

class ToGlyphMethodPyFromAlpha(ToGlyphMethodPy):
    """
    The alpha of the glyph texture is the glyph index, as in a texture made with
    ``TextureBufferPy.add_text_texture``. A space leaves the cell untouched.
    """

    def __init__(self) -> "ToGlyphMethodPyFromAlpha": ...

class ToGlyphMethodPyMap4Luminance(ToGlyphMethodPy):
    glyph_idx: tuple[int, int, int, int]
    # glyph_set: (u8, u8, u8, u8)
    def __init__(
        self, glyph_set: tuple[int, int, int, int]
    ) -> "ToGlyphMethodPyMap4Luminance": ...

class BaseTexturePy(MaterialPy):
    albedo_texture_idx: int
    albedo_texture_subid: int
    glyph_texture_idx: int
    glyph_texture_subid: int

    front: bool
    back: bool
    glyph: bool
    glyph_uv_0: bool

    front_uv_0: bool
    back_uv_0: bool
    glyph_method: "ToGlyphMethodPy"
    blend_mode: str
    glyph_policy: str
    cutout: bool
    """A texel that draws nothing (alpha 0) hides nothing: the rasterizer drops it."""

    def __init__(
        self,
        albedo_texture_idx: int,
        albedo_texture_subid: int = 0,
        glyph_texture_idx: int = 0,
        glyph_texture_subid: int = 0,
        front: bool = True,
        back: bool = False,
        glyph: bool = False,
        glyph_uv_0: bool = True,
        front_uv_0: bool = True,
        back_uv_0: bool = True,
        glyph_method: "ToGlyphMethodPy" = ...,
        blend_mode: str | None = None,
        glyph_policy: str | None = None,
        cutout: bool = False,
    ) -> "BaseTexturePy": ...

class ShaderPy(MaterialPy):
    bytecode: bytes
    ssa_json: str | None
    time_f32_reg: int | None
    delta_time_f32_reg: int | None
    frame_i32_reg: int | None
    resolution_v2_reg: int | None
    near_f32_reg: int | None
    far_f32_reg: int | None
    front_facing_bool_reg: int | None
    frag_depth_f32_reg: int | None
    line_coord_f32_reg: int | None
    point_coord_v2_reg: int | None
    default_glyph: int | None
    register_seed: list[dict[int, object]] | None
    blend_mode: str
    glyph_policy: str
    cutout: bool
    """
    A cell the shader leaves empty (alpha 0 for the front and the back colors) hides
    nothing: the rasterizer drops it.
    """

    def __init__(
        self,
        bytecode: bytes,
        time_f32_reg: int | None = ...,
        delta_time_f32_reg: int | None = ...,
        resolution_v2_reg: int | None = ...,
        front_facing_bool_reg: int | None = ...,
        frag_depth_f32_reg: int | None = ...,
        line_coord_f32_reg: int | None = ...,
        point_coord_v2_reg: int | None = ...,
        default_glyph: int | None = ...,
        register_seed: list[dict[int, object]] | None = ...,
        frame_i32_reg: int | None = ...,
        near_f32_reg: int | None = ...,
        far_f32_reg: int | None = ...,
        blend_mode: str | None = None,
        glyph_policy: str | None = None,
        ssa_json: str | None = ...,
        cutout: bool = False,
    ) -> "ShaderPy": ...

    def run_seeded(self) -> tuple: ...
