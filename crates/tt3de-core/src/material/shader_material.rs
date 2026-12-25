use std::cell::RefCell;
use std::collections::HashMap;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Arc;

use nalgebra_glm::{vec2, vec3, Vec2, Vec3, Vec4};

use crate::{
    drawbuffer::{
        blend::{BlendMode, GlyphPolicy},
        drawbuffer::{CanvasCell, Color, DepthBufferCell, PixInfo},
    },
    primitivbuffer::primitivbuffer::PrimitiveElements,
    texturebuffer::texture_buffer::TextureBuffer,
    ttsl::{
        ir::{IrTy, TtslSsaModule},
        jit::{compile_ttsl, CompiledShader, JitError},
        Registers,
    },
    vertexbuffer::uv_buffer::UVBuffer,
};

use super::materials::RenderMaterial;

/// Incremented at the start of each full-buffer [`crate::drawbuffer::drawbuffer::apply_material_on`]
/// / [`crate::drawbuffer::drawbuffer::apply_material_on_parallel`] pass so thread-local shader register
/// caches do not reuse state across passes (e.g. after seed/uniform updates).
static MATERIAL_APPLY_GENERATION: AtomicU64 = AtomicU64::new(0);

pub(super) fn bump_material_apply_generation() {
    MATERIAL_APPLY_GENERATION.fetch_add(1, Ordering::AcqRel);
}

#[derive(Clone)]
pub struct ShaderMaterial {
    pub compiled: Arc<CompiledShader>,
    pub seed_regs: ShaderSeedRegisters,
    pub input_binding: ShaderInputBinding,
    pub default_glyph: Option<u8>,
    pub blend_mode: BlendMode,
    pub glyph_policy: GlyphPolicy,
    /// A cell the shader leaves empty hides nothing: see
    /// [`super::materials::Material::cutout`].
    pub cutout: bool,
    /// Type and register of every named input of the shader (uniforms and built-ins),
    /// as listed by the compiled module. See [`ShaderMaterial::set_uniform`].
    pub uniforms: Arc<HashMap<String, (IrTy, usize)>>,
    /// ``tt_Resolution`` is the size of the buffer being shaded, until the host gives a
    /// value with [`ShaderMaterial::set_resolution_cells`]; that value is then kept.
    pub resolution_from_host: bool,
    /// The shader calls a ``tt_previous*`` function: the draw buffer must keep each frame.
    pub reads_previous_frame: bool,
}

/// A value for [`ShaderMaterial::set_uniform`].
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum UniformValue {
    Bool(bool),
    I32(i32),
    F32(f32),
    V2(Vec2),
    V3(Vec3),
    V4(Vec4),
}

impl UniformValue {
    pub fn ty(&self) -> IrTy {
        match self {
            UniformValue::Bool(_) => IrTy::Bool,
            UniformValue::I32(_) => IrTy::I32,
            UniformValue::F32(_) => IrTy::F32,
            UniformValue::V2(_) => IrTy::V2,
            UniformValue::V3(_) => IrTy::V3,
            UniformValue::V4(_) => IrTy::V4,
        }
    }
}

/// Why [`ShaderMaterial::set_uniform`] refused a value.
#[derive(Clone, Debug, PartialEq)]
pub enum UniformError {
    /// The shader has no input of that name.
    Unknown(String),
    /// The value is not of the type the shader declares.
    TypeMismatch {
        name: String,
        expected: IrTy,
        got: IrTy,
    },
}

impl std::fmt::Display for UniformError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            UniformError::Unknown(name) => write!(f, "the shader has no uniform named '{name}'"),
            UniformError::TypeMismatch {
                name,
                expected,
                got,
            } => write!(
                f,
                "uniform '{name}' is declared as {expected:?}, got a {got:?} value"
            ),
        }
    }
}

impl std::error::Error for UniformError {}

#[derive(Clone)]
pub struct ShaderSeedRegisters {
    regs: Registers,
}

impl ShaderSeedRegisters {
    pub fn new() -> Self {
        Self {
            regs: Registers::new(),
        }
    }

    pub fn from_registers(regs: Registers) -> Self {
        Self { regs }
    }

    pub fn clone_registers(&self) -> Registers {
        self.regs.clone()
    }

    /// Copies the seed register banks into `dst` (same effect as assigning `clone_registers()`).
    pub fn copy_seed_into(&self, dst: &mut Registers) {
        dst.clone_from(&self.regs);
    }

    pub fn set_f32(&mut self, reg_id: usize, value: f32) {
        if reg_id < self.regs.f32_.len() {
            self.regs.f32_[reg_id] = value;
        }
    }

    pub fn set_bool(&mut self, reg_id: usize, value: bool) {
        if reg_id < self.regs.bool_.len() {
            self.regs.bool_[reg_id] = value;
        }
    }

    pub fn get_bool(&self, reg_id: usize) -> bool {
        reg_id < self.regs.bool_.len() && self.regs.bool_[reg_id]
    }

    pub fn get_v3(&self, reg_id: usize) -> Vec3 {
        if reg_id < self.regs.v3.len() {
            self.regs.v3[reg_id]
        } else {
            Vec3::zeros()
        }
    }

    pub fn get_v4(&self, reg_id: usize) -> Vec4 {
        if reg_id < self.regs.v4.len() {
            self.regs.v4[reg_id]
        } else {
            Vec4::zeros()
        }
    }

    pub fn set_v3(&mut self, reg_id: usize, value: Vec3) {
        if reg_id < self.regs.v3.len() {
            self.regs.v3[reg_id] = value;
        }
    }

    pub fn set_v4(&mut self, reg_id: usize, value: Vec4) {
        if reg_id < self.regs.v4.len() {
            self.regs.v4[reg_id] = value;
        }
    }

    pub fn get_f32(&self, reg_id: usize) -> f32 {
        if reg_id < self.regs.f32_.len() {
            self.regs.f32_[reg_id]
        } else {
            0.0
        }
    }

    pub fn set_i32(&mut self, reg_id: usize, value: i32) {
        if reg_id < self.regs.i32_.len() {
            self.regs.i32_[reg_id] = value;
        }
    }

    pub fn get_i32(&self, reg_id: usize) -> i32 {
        if reg_id < self.regs.i32_.len() {
            self.regs.i32_[reg_id]
        } else {
            0
        }
    }

    pub fn set_v2(&mut self, reg_id: usize, value: Vec2) {
        if reg_id < self.regs.v2.len() {
            self.regs.v2[reg_id] = value;
        }
    }

    pub fn get_v2(&self, reg_id: usize) -> Vec2 {
        if reg_id < self.regs.v2.len() {
            self.regs.v2[reg_id]
        } else {
            Vec2::zeros()
        }
    }
}

impl Default for ShaderSeedRegisters {
    fn default() -> Self {
        Self::new()
    }
}

#[derive(Clone, Copy)]
pub struct ShaderInputBinding {
    /// Register for ``tt_FragCoord`` (``vec2``, column and row of the cell); default ``1``.
    pub fragcoord_v2_reg: usize,
    pub uv_v2_reg: usize,
    pub uv1_v2_reg: usize,
    pub fragpos_v2_reg: usize,
    pub uv_v3_reg: usize,
    pub uv1_v3_reg: usize,
    /// Register for ``tt_Normal`` (``vec3``, view-space interpolated geometric normal); default ``2``.
    pub normal_v3_reg: usize,
    /// Register for ``tt_ViewPos`` (``vec3``, view-space fragment position); default ``3``.
    pub view_pos_v3_reg: usize,
    pub primitive_id_i32_reg: usize,
    pub material_id_i32_reg: usize,
    pub node_id_i32_reg: usize,
    pub geometry_id_i32_reg: usize,
    pub time_f32_reg: Option<usize>,
    /// Register for ``tt_DeltaTime`` (``float``, seconds); updated via seed only — not per pixel.
    pub delta_time_f32_reg: Option<usize>,
    /// Register for ``tt_Frame`` (``int``); updated via seed only — not per pixel.
    pub frame_i32_reg: Option<usize>,
    /// Register index for ``tt_Resolution`` (``glm.vec2`` uniform); updated via seed only — not per pixel.
    pub resolution_v2_reg: Option<usize>,
    /// Register for ``tt_Near`` (``float``, near clip distance); updated via seed only — not per pixel.
    pub near_f32_reg: Option<usize>,
    /// Register for ``tt_Far`` (``float``, far clip distance); updated via seed only — not per pixel.
    pub far_f32_reg: Option<usize>,
    /// Register for ``tt_FrontFacing`` (``bool``); updated from ``PixInfo::front_facing`` each pixel.
    pub front_facing_bool_reg: Option<usize>,
    /// Register for ``tt_FragDepth`` (``float``); updated from the active depth layer each pixel.
    pub frag_depth_f32_reg: Option<usize>,
    /// Register for ``tt_LineCoord`` (``float``, typically \[0, 1\] along rasterized lines).
    pub line_coord_f32_reg: Option<usize>,
    /// Register for ``tt_PointCoord`` (``vec2``, typically \[0, 1\] within a point sprite).
    pub point_coord_v2_reg: Option<usize>,
}

impl Default for ShaderInputBinding {
    fn default() -> Self {
        // Must match `RegisterAllocatorPass` in `python/tt3de/ttsl/compiler.py`: built-in
        // pixel vec2s are allocated V2 registers 1..=5 in order for `tt_FragCoord`,
        // `tt_TexCoord0`, `tt_TexCoord1`, `tt_FragPos`, `tt_PointCoord`. PixInfo UVs belong in registers 2–3;
        // `tt_FragPos` is filled from `PixInfo::frag_pos` (see `DrawBuffer::set_depth_content`).
        // `tt_PrimitiveID` is pinned by the allocator to `regs.i32_[0]`; the remaining PixInfo
        // i32 IDs (material_id / node_id / geometry_id) are not yet TTSL-named and live in the
        // i32 indices the allocator reserves (1..=3) so they cannot alias user temps.
        // `v3` bank: UV bridge uses 0–1; `tt_Normal` uses 2; `tt_ViewPos` uses 3.
        Self {
            fragcoord_v2_reg: 1,
            uv_v2_reg: 2,
            uv1_v2_reg: 3,
            fragpos_v2_reg: 4,
            uv_v3_reg: 0,
            uv1_v3_reg: 1,
            normal_v3_reg: 2,
            view_pos_v3_reg: 3,
            primitive_id_i32_reg: 0,
            material_id_i32_reg: 1,
            node_id_i32_reg: 2,
            geometry_id_i32_reg: 3,
            time_f32_reg: None,
            delta_time_f32_reg: None,
            frame_i32_reg: None,
            resolution_v2_reg: None,
            near_f32_reg: None,
            far_f32_reg: None,
            front_facing_bool_reg: None,
            frag_depth_f32_reg: None,
            line_coord_f32_reg: None,
            point_coord_v2_reg: None,
        }
    }
}

pub(crate) fn write_per_pixel_inputs_to_registers<const DEPTHLAYER: usize>(
    bind: &ShaderInputBinding,
    pixinfo: &PixInfo<f32>,
    depth_cell: &DepthBufferCell<f32, DEPTHLAYER>,
    depth_layer: usize,
    regs: &mut Registers,
) {
    regs.v2[bind.uv_v2_reg] = pixinfo.uv;
    regs.v2[bind.uv1_v2_reg] = pixinfo.uv_1;
    regs.v2[bind.fragpos_v2_reg] = pixinfo.frag_pos;
    regs.v2[bind.fragcoord_v2_reg] = pixinfo.frag_coord;
    regs.v3[bind.uv_v3_reg] = vec3(pixinfo.uv.x, pixinfo.uv.y, 0.0);
    regs.v3[bind.uv1_v3_reg] = vec3(pixinfo.uv_1.x, pixinfo.uv_1.y, 0.0);
    regs.v3[bind.normal_v3_reg] = pixinfo.normal;
    regs.v3[bind.view_pos_v3_reg] = pixinfo.view_pos;
    regs.i32_[bind.primitive_id_i32_reg] = pixinfo.primitive_id as i32;
    regs.i32_[bind.material_id_i32_reg] = pixinfo.material_id as i32;
    regs.i32_[bind.node_id_i32_reg] = pixinfo.node_id as i32;
    regs.i32_[bind.geometry_id_i32_reg] = pixinfo.geometry_id as i32;
    if let Some(reg_id) = bind.front_facing_bool_reg {
        if reg_id < regs.bool_.len() {
            regs.bool_[reg_id] = pixinfo.front_facing;
        }
    }
    if let Some(reg_id) = bind.frag_depth_f32_reg {
        if reg_id < regs.f32_.len() && depth_layer < DEPTHLAYER {
            regs.f32_[reg_id] = depth_cell.depth[depth_layer];
        }
    }
    if let Some(reg_id) = bind.line_coord_f32_reg {
        if reg_id < regs.f32_.len() {
            regs.f32_[reg_id] = pixinfo.line_coord;
        }
    }
    if let Some(reg_id) = bind.point_coord_v2_reg {
        if reg_id < regs.v2.len() {
            regs.v2[reg_id] = pixinfo.point_coord;
        }
    }
}

impl ShaderMaterial {
    fn with_compiled(compiled: CompiledShader, ssa: &TtslSsaModule) -> Self {
        let uniforms = ssa
            .inputs
            .iter()
            .filter_map(|input| {
                input
                    .reg
                    .map(|reg| (input.name.clone(), (input.ty, reg as usize)))
            })
            .collect::<HashMap<String, (IrTy, usize)>>();
        // A shader that declares ``tt_Resolution`` gets it without any host call.
        let mut input_binding = ShaderInputBinding::default();
        if let Some(&(IrTy::V2, reg)) = uniforms.get("tt_Resolution") {
            input_binding.resolution_v2_reg = Some(reg);
        }
        Self {
            uniforms: Arc::new(uniforms),
            resolution_from_host: false,
            reads_previous_frame: ssa
                .blocks
                .iter()
                .flat_map(|block| &block.instrs)
                .any(|instr| instr.op.starts_with("tt_previous")),
            compiled: Arc::new(compiled),
            seed_regs: ShaderSeedRegisters::default(),
            input_binding,
            default_glyph: None,
            blend_mode: BlendMode::Replace,
            glyph_policy: GlyphPolicy::PreserveExisting,
            cutout: false,
        }
    }

    /// Compile a post-SSA module; this is the production shader execute path.
    pub fn from_ssa(ssa: &TtslSsaModule) -> Result<Self, JitError> {
        Ok(Self::with_compiled(compile_ttsl(ssa)?, ssa))
    }

    /// Parse dumped SSA JSON and compile it.
    pub fn from_ssa_json(json: &str) -> Result<Self, JitError> {
        let ssa = TtslSsaModule::from_json(json).map_err(JitError::Ir)?;
        Self::from_ssa(&ssa)
    }

    /// Changes the value of a uniform, by the name it has in the shader source.
    ///
    /// The value is written in the seed registers, like [`Self::set_time_seconds`], so it
    /// applies from the next material pass and costs nothing per cell. The type must be
    /// the declared one, except that an integer is accepted for a `float` uniform.
    ///
    /// Any named input can be written, but the engine overwrites the per-cell built-ins
    /// (`tt_TexCoord0`, `tt_FragPos`, ...) for every cell.
    pub fn set_uniform(&mut self, name: &str, value: UniformValue) -> Result<(), UniformError> {
        let &(ty, reg) = self
            .uniforms
            .get(name)
            .ok_or_else(|| UniformError::Unknown(name.to_string()))?;
        match (ty, value) {
            (IrTy::Bool, UniformValue::Bool(v)) => self.seed_regs.set_bool(reg, v),
            (IrTy::I32, UniformValue::I32(v)) => self.seed_regs.set_i32(reg, v),
            (IrTy::F32, UniformValue::F32(v)) => self.seed_regs.set_f32(reg, v),
            (IrTy::F32, UniformValue::I32(v)) => self.seed_regs.set_f32(reg, v as f32),
            (IrTy::V2, UniformValue::V2(v)) => self.seed_regs.set_v2(reg, v),
            (IrTy::V3, UniformValue::V3(v)) => self.seed_regs.set_v3(reg, v),
            (IrTy::V4, UniformValue::V4(v)) => self.seed_regs.set_v4(reg, v),
            (expected, got) => {
                return Err(UniformError::TypeMismatch {
                    name: name.to_string(),
                    expected,
                    got: got.ty(),
                })
            }
        }
        Ok(())
    }

    /// Current value of a uniform in the seed registers, or `None` for an unknown name.
    pub fn get_uniform(&self, name: &str) -> Option<UniformValue> {
        let &(ty, reg) = self.uniforms.get(name)?;
        Some(match ty {
            IrTy::Bool => UniformValue::Bool(self.seed_regs.get_bool(reg)),
            IrTy::I32 => UniformValue::I32(self.seed_regs.get_i32(reg)),
            IrTy::F32 => UniformValue::F32(self.seed_regs.get_f32(reg)),
            IrTy::V2 => UniformValue::V2(self.seed_regs.get_v2(reg)),
            IrTy::V3 => UniformValue::V3(self.seed_regs.get_v3(reg)),
            IrTy::V4 => UniformValue::V4(self.seed_regs.get_v4(reg)),
        })
    }

    /// Identity shader: return the V4/V4/I32 values already in the named register slots.
    pub fn passthrough_ret(front_reg: u32, back_reg: u32, glyph_reg: u32) -> Self {
        Self::from_ssa(&TtslSsaModule::passthrough_ret(
            front_reg, back_reg, glyph_reg,
        ))
        .expect("passthrough SSA compiles")
    }

    pub fn with_seed_registers(mut self, seed_regs: ShaderSeedRegisters) -> Self {
        self.seed_regs = seed_regs;
        self
    }

    pub fn with_input_binding(mut self, input_binding: ShaderInputBinding) -> Self {
        self.input_binding = input_binding;
        self
    }

    pub fn with_time_f32_reg(mut self, time_f32_reg: Option<usize>) -> Self {
        self.input_binding.time_f32_reg = time_f32_reg;
        self
    }

    pub fn with_delta_time_f32_reg(mut self, delta_time_f32_reg: Option<usize>) -> Self {
        self.input_binding.delta_time_f32_reg = delta_time_f32_reg;
        self
    }

    pub fn with_frame_i32_reg(mut self, frame_i32_reg: Option<usize>) -> Self {
        self.input_binding.frame_i32_reg = frame_i32_reg;
        self
    }

    pub fn with_resolution_v2_reg(mut self, resolution_v2_reg: Option<usize>) -> Self {
        self.input_binding.resolution_v2_reg = resolution_v2_reg;
        self
    }

    pub fn with_near_f32_reg(mut self, near_f32_reg: Option<usize>) -> Self {
        self.input_binding.near_f32_reg = near_f32_reg;
        self
    }

    pub fn with_far_f32_reg(mut self, far_f32_reg: Option<usize>) -> Self {
        self.input_binding.far_f32_reg = far_f32_reg;
        self
    }

    pub fn with_front_facing_bool_reg(mut self, front_facing_bool_reg: Option<usize>) -> Self {
        self.input_binding.front_facing_bool_reg = front_facing_bool_reg;
        self
    }

    pub fn with_frag_depth_f32_reg(mut self, frag_depth_f32_reg: Option<usize>) -> Self {
        self.input_binding.frag_depth_f32_reg = frag_depth_f32_reg;
        self
    }

    pub fn with_line_coord_f32_reg(mut self, line_coord_f32_reg: Option<usize>) -> Self {
        self.input_binding.line_coord_f32_reg = line_coord_f32_reg;
        self
    }

    pub fn with_point_coord_v2_reg(mut self, point_coord_v2_reg: Option<usize>) -> Self {
        self.input_binding.point_coord_v2_reg = point_coord_v2_reg;
        self
    }

    pub fn set_time_seconds(&mut self, seconds: f32) {
        if let Some(reg_id) = self.input_binding.time_f32_reg {
            self.seed_regs.set_f32(reg_id, seconds);
        }
    }

    pub fn set_delta_time_seconds(&mut self, dt_seconds: f32) {
        if let Some(reg_id) = self.input_binding.delta_time_f32_reg {
            self.seed_regs.set_f32(reg_id, dt_seconds);
        }
    }

    pub fn set_frame_counter(&mut self, frame: u32) {
        let value = frame.min(i32::MAX as u32) as i32;
        if let Some(reg_id) = self.input_binding.frame_i32_reg {
            self.seed_regs.set_i32(reg_id, value);
        }
    }

    /// Writes ``tt_Resolution`` as ``(width_cells, height_cells)``. Non-positive components become ``1.0``.
    /// Without this call the shader gets the size of the buffer being shaded; after it,
    /// the given value is kept.
    pub fn set_resolution_cells(&mut self, width_cells: f32, height_cells: f32) {
        self.resolution_from_host = true;
        let w = if width_cells > 0.0 { width_cells } else { 1.0 };
        let h = if height_cells > 0.0 {
            height_cells
        } else {
            1.0
        };
        if let Some(reg_id) = self.input_binding.resolution_v2_reg {
            self.seed_regs.set_v2(reg_id, vec2(w, h));
        }
    }

    pub fn set_near_clip_distance(&mut self, near: f32) {
        if let Some(reg_id) = self.input_binding.near_f32_reg {
            self.seed_regs.set_f32(reg_id, near);
        }
    }

    pub fn set_far_clip_distance(&mut self, far: f32) {
        if let Some(reg_id) = self.input_binding.far_f32_reg {
            self.seed_regs.set_f32(reg_id, far);
        }
    }

    pub fn with_default_glyph(mut self, default_glyph: Option<u8>) -> Self {
        self.default_glyph = default_glyph;
        self
    }

    pub fn with_blend_mode(mut self, blend_mode: BlendMode) -> Self {
        self.blend_mode = blend_mode;
        self
    }

    pub fn with_glyph_policy(mut self, glyph_policy: GlyphPolicy) -> Self {
        self.glyph_policy = glyph_policy;
        self
    }

    pub fn with_cutout(mut self, cutout: bool) -> Self {
        self.cutout = cutout;
        self
    }
}

/// Thread-local TTSL register scratch + cache key for skipping redundant seed copies.
///
/// After each compiled run, we [`ShaderSeedRegisters::copy_seed_into`] the TLS buffer again so the
/// VM’s clobbered registers do not leak into the next pixel. When the next invocation targets the
/// same `(material_id, ShaderMaterial)` as the previous one on this OS thread **within the same
/// apply generation**, we can skip the initial seed reload and only patch per-pixel inputs.
struct ShaderRenderTls {
    apply_generation: u64,
    last_shader_bits: usize,
    last_material_id: usize,
    /// Size in cells of the buffer this thread is shading (see [`set_pass_resolution`]).
    resolution: Vec2,
    regs: Registers,
}

impl ShaderRenderTls {
    fn new() -> Self {
        Self {
            apply_generation: u64::MAX,
            last_shader_bits: 0,
            last_material_id: usize::MAX,
            resolution: vec2(1.0, 1.0),
            regs: Registers::new(),
        }
    }

    fn sync_apply_generation(&mut self) {
        let g = MATERIAL_APPLY_GENERATION.load(Ordering::Relaxed);
        if self.apply_generation != g {
            self.apply_generation = g;
            self.last_shader_bits = 0;
            self.last_material_id = usize::MAX;
        }
    }
}

thread_local! {
    static SHADER_RENDER_TLS: RefCell<ShaderRenderTls> = RefCell::new(ShaderRenderTls::new());
}

/// Size of the buffer the calling thread is about to shade: ``tt_Resolution`` for shaders
/// whose host did not set one.
pub(super) fn set_pass_resolution(col_count: usize, row_count: usize) {
    SHADER_RENDER_TLS.with(|tls| {
        tls.borrow_mut().resolution = vec2(col_count.max(1) as f32, row_count.max(1) as f32);
    });
}

/// Clears the `(shader, material_id)` TLS fast-path key so the next [`ShaderMaterial::render_mat`]
/// reloads the seed. Used in tests; production relies on [`bump_material_apply_generation`] each pass.
#[cfg(test)]
pub(super) fn test_only_force_tls_shader_cache_miss() {
    SHADER_RENDER_TLS.with(|tls| {
        let mut t = tls.borrow_mut();
        t.last_shader_bits = 0;
        t.last_material_id = usize::MAX;
    });
}

impl<const TEXTURE_BUFFER_SIZE: usize, const DEPTHLAYER: usize>
    RenderMaterial<TEXTURE_BUFFER_SIZE, DEPTHLAYER> for ShaderMaterial
{
    fn render_mat(
        &self,
        cell: &mut CanvasCell,
        depth_cell: &DepthBufferCell<f32, DEPTHLAYER>,
        depth_layer: usize,
        pixinfo: &PixInfo<f32>,
        _primitive_element: &PrimitiveElements,
        texture_buffer: &TextureBuffer<TEXTURE_BUFFER_SIZE>,
        _uv_buffer: &UVBuffer<f32>,
    ) {
        let self_bits = self as *const ShaderMaterial as usize;
        let material_id = pixinfo.material_id;

        SHADER_RENDER_TLS.with(|tls| {
            let mut t = tls.borrow_mut();
            t.sync_apply_generation();

            let cache_hit = t.last_shader_bits == self_bits && t.last_material_id == material_id;
            if !cache_hit {
                self.seed_regs.copy_seed_into(&mut t.regs);
                t.last_shader_bits = self_bits;
                t.last_material_id = material_id;
            }

            let bind = self.input_binding;
            let pass_resolution = t.resolution;
            let regs = &mut t.regs;
            write_per_pixel_inputs_to_registers(&bind, pixinfo, depth_cell, depth_layer, regs);
            if !self.resolution_from_host {
                if let Some(reg_id) = bind.resolution_v2_reg {
                    regs.v2[reg_id] = pass_resolution;
                }
            }

            let lights = crate::lightbuffer::current_frame_lights()
                .map(|b| b as &dyn crate::ttsl::TtslLightEnv);
            let (front, back, glyph) = self.compiled.run(
                regs,
                Some(texture_buffer as &dyn crate::ttsl::TtslTextureEnv),
                lights,
            );
            cell.front_color = Color::new_from_vec4(&front);
            cell.back_color = Color::new_from_vec4(&back);
            if glyph == 0 {
                if let Some(default_glyph) = self.default_glyph {
                    cell.glyph = default_glyph;
                } else {
                    cell.glyph = 0;
                }
            } else {
                cell.glyph = glyph.clamp(0, 255) as u8;
            }

            // Restore seed snapshot so a cache hit on the next invocation starts from correct banks.
            self.seed_regs.copy_seed_into(regs);
        });
    }
}

#[cfg(test)]
mod tests {
    use nalgebra_glm::{vec2, vec4};

    use crate::{
        drawbuffer::drawbuffer::PixInfo,
        primitivbuffer::{primitiv_triangle::PTriangle3D, primitivbuffer::PrimitiveElements},
        texturebuffer::texture_buffer::TextureBuffer,
        ttsl::Registers,
        vertexbuffer::uv_buffer::UVBuffer,
    };

    use super::*;

    #[test]
    fn test_shader_material_writes_front_back_and_glyph() {
        let mut canvas_cell = CanvasCell::default();
        let depth_cell: DepthBufferCell<f32, 2> = DepthBufferCell::new();
        let mut pixinfo = PixInfo::new();
        pixinfo.material_id = 42;

        let primitive_element = PrimitiveElements::Triangle3D(PTriangle3D::zero());
        let texture_buffer: TextureBuffer<16> = TextureBuffer::new(1);
        let uv_buffer: UVBuffer<f32> = UVBuffer::new(4);

        let mut regs = Registers::new();
        regs.v4[0] = vec4(0.5, 0.25, 0.0, 1.0);
        regs.v4[1] = vec4(0.25, 0.75, 0.0, 0.5);
        let shader = ShaderMaterial::passthrough_ret(0, 1, 1)
            .with_seed_registers(ShaderSeedRegisters::from_registers(regs));

        shader.render_mat(
            &mut canvas_cell,
            &depth_cell,
            0,
            &pixinfo,
            &primitive_element,
            &texture_buffer,
            &uv_buffer,
        );

        assert_eq!(canvas_cell.front_color, Color::new(128, 64, 0, 255));
        assert_eq!(canvas_cell.back_color, Color::new(64, 192, 0, 128));
        assert_eq!(canvas_cell.glyph, 42);
    }

    #[test]
    fn test_shader_material_uses_seed_registers() {
        let mut canvas_cell = CanvasCell::default();
        let depth_cell: DepthBufferCell<f32, 2> = DepthBufferCell::new();
        let pixinfo = PixInfo::new();

        let primitive_element = PrimitiveElements::Triangle3D(PTriangle3D::zero());
        let texture_buffer: TextureBuffer<16> = TextureBuffer::new(1);
        let uv_buffer: UVBuffer<f32> = UVBuffer::new(4);

        let mut regs = Registers::new();
        regs.v4[7] = vec4(0.2, 0.4, 0.6, 1.0);
        regs.i32_[9] = 99;

        let shader = ShaderMaterial::passthrough_ret(7, 7, 9)
            .with_seed_registers(ShaderSeedRegisters::from_registers(regs));

        shader.render_mat(
            &mut canvas_cell,
            &depth_cell,
            0,
            &pixinfo,
            &primitive_element,
            &texture_buffer,
            &uv_buffer,
        );

        assert_eq!(canvas_cell.front_color, Color::new(51, 102, 153, 255));
        assert_eq!(canvas_cell.back_color, Color::new(51, 102, 153, 255));
        assert_eq!(canvas_cell.glyph, 99);
    }

    #[test]
    fn test_set_uniform_by_name_writes_the_declared_register() {
        // `passthrough_ret` names its three inputs "front", "back" and "glyph".
        let mut shader = ShaderMaterial::passthrough_ret(7, 8, 9);
        shader
            .set_uniform("front", UniformValue::V4(vec4(0.2, 0.4, 0.6, 1.0)))
            .unwrap();
        shader.set_uniform("glyph", UniformValue::I32(65)).unwrap();
        assert_eq!(shader.seed_regs.get_v4(7), vec4(0.2, 0.4, 0.6, 1.0));
        assert_eq!(shader.seed_regs.get_i32(9), 65);
        assert_eq!(shader.get_uniform("glyph"), Some(UniformValue::I32(65)));
        assert_eq!(shader.get_uniform("nope"), None);
    }

    /// A shader whose front color is
    /// ``vec4(tt_Resolution.x, tt_Resolution.y, tt_FragCoord.x, tt_FragCoord.y) / 256``:
    /// the color bytes of the cell are then the four values.
    fn resolution_and_fragcoord_shader() -> ShaderMaterial {
        let json = r#"{
            "version": 1,
            "entry": 0,
            "inputs": [
                {"name": "tt_FragCoord", "ty": "V2", "temp": 1, "reg": 1},
                {"name": "tt_Resolution", "ty": "V2", "temp": 2, "reg": 9}
            ],
            "temps": {
                "1": "V2", "2": "V2", "3": "F32", "4": "F32", "5": "F32", "6": "F32",
                "7": "V4", "8": "I32", "9": "F32", "10": "V4"
            },
            "consts": [
                {"id": 0, "ty": "I32", "value": [0]},
                {"id": 1, "ty": "F32", "value": [256.0]}
            ],
            "blocks": [{
                "id": 0,
                "name": "entry",
                "instrs": [
                    {"op": "read_axis_x", "ty": "F32", "dst": 3, "src": [2]},
                    {"op": "read_axis_y", "ty": "F32", "dst": 4, "src": [2]},
                    {"op": "read_axis_x", "ty": "F32", "dst": 5, "src": [1]},
                    {"op": "read_axis_y", "ty": "F32", "dst": 6, "src": [1]},
                    {"op": "store_vec_from_scalar", "ty": "V4", "dst": 7, "src": [3, 4, 5, 6]},
                    {"op": "load_const", "ty": "F32", "dst": 9, "imm": 1},
                    {"op": "div", "ty": "V4", "dst": 10, "src": [7, 9]},
                    {"op": "load_const", "ty": "I32", "dst": 8, "imm": 0},
                    {"op": "ret", "src": [10, 10, 8]}
                ]
            }]
        }"#;
        ShaderMaterial::from_ssa_json(json).expect("shader compiles")
    }

    /// Shade one cell as a new material pass would, and return its front color bytes.
    fn shade_cell(shader: &ShaderMaterial, pixinfo: &PixInfo<f32>) -> (u8, u8, u8, u8) {
        let depth_cell: DepthBufferCell<f32, 2> = DepthBufferCell::new();
        let primitive_element = PrimitiveElements::Triangle3D(PTriangle3D::zero());
        let texture_buffer: TextureBuffer<16> = TextureBuffer::new(1);
        let uv_buffer: UVBuffer<f32> = UVBuffer::new(4);
        super::test_only_force_tls_shader_cache_miss();
        let mut cell = CanvasCell::default();
        shader.render_mat(
            &mut cell,
            &depth_cell,
            0,
            pixinfo,
            &primitive_element,
            &texture_buffer,
            &uv_buffer,
        );
        let c = cell.front_color;
        (c.r, c.g, c.b, c.a)
    }

    #[test]
    fn test_resolution_register_is_found_by_name() {
        let shader = resolution_and_fragcoord_shader();
        assert_eq!(shader.input_binding.resolution_v2_reg, Some(9));
        assert!(!shader.resolution_from_host);
    }

    #[test]
    fn test_frag_coord_is_written_from_the_pixel() {
        let shader = resolution_and_fragcoord_shader();
        let mut pixinfo = PixInfo::new();
        pixinfo.frag_coord = vec2(7.0, 3.0);
        let (_, _, col, row) = shade_cell(&shader, &pixinfo);
        assert_eq!((col, row), (7, 3));
    }

    #[test]
    fn test_resolution_is_the_pass_size_until_the_host_sets_one() {
        let mut shader = resolution_and_fragcoord_shader();
        let pixinfo = PixInfo::new();

        super::set_pass_resolution(80, 24);
        let (width, height, _, _) = shade_cell(&shader, &pixinfo);
        assert_eq!((width, height), (80, 24));

        shader.set_resolution_cells(50.0, 10.0);
        let (width, height, _, _) = shade_cell(&shader, &pixinfo);
        assert_eq!((width, height), (50, 10));
    }

    #[test]
    fn test_set_uniform_refuses_unknown_names_and_wrong_types() {
        let mut shader = ShaderMaterial::passthrough_ret(7, 8, 9);
        assert_eq!(
            shader.set_uniform("u_missing", UniformValue::F32(1.0)),
            Err(UniformError::Unknown("u_missing".to_string()))
        );
        assert_eq!(
            shader.set_uniform("glyph", UniformValue::F32(1.0)),
            Err(UniformError::TypeMismatch {
                name: "glyph".to_string(),
                expected: IrTy::I32,
                got: IrTy::F32,
            })
        );
        assert_eq!(shader.seed_regs.get_i32(9), 0);
    }

    #[test]
    fn test_set_uniform_is_rendered_on_the_next_pass() {
        let depth_cell: DepthBufferCell<f32, 2> = DepthBufferCell::new();
        let pixinfo = PixInfo::new();
        let primitive_element = PrimitiveElements::Triangle3D(PTriangle3D::zero());
        let texture_buffer: TextureBuffer<16> = TextureBuffer::new(1);
        let uv_buffer: UVBuffer<f32> = UVBuffer::new(4);
        let mut shader = ShaderMaterial::passthrough_ret(7, 7, 9);
        shader
            .set_uniform("front", UniformValue::V4(vec4(0.0, 1.0, 0.0, 1.0)))
            .unwrap();

        // a new material pass, as `apply_material_on` starts one
        super::test_only_force_tls_shader_cache_miss();
        let mut cell = CanvasCell::default();
        shader.render_mat(
            &mut cell,
            &depth_cell,
            0,
            &pixinfo,
            &primitive_element,
            &texture_buffer,
            &uv_buffer,
        );
        assert_eq!(cell.front_color, Color::new(0, 255, 0, 255));
    }

    #[test]
    fn test_shader_material_time_uniform_setter_updates_seed_register() {
        let mut shader = ShaderMaterial::passthrough_ret(0, 0, 0).with_time_f32_reg(Some(12));
        shader.set_time_seconds(3.25);
        assert_eq!(shader.seed_regs.get_f32(12), 3.25);
    }

    #[test]
    fn test_shader_material_delta_time_uniform_setter_updates_seed_register() {
        let mut shader = ShaderMaterial::passthrough_ret(0, 0, 0).with_delta_time_f32_reg(Some(11));
        shader.set_delta_time_seconds(1.0 / 60.0);
        assert_eq!(shader.seed_regs.get_f32(11), 1.0 / 60.0);
    }

    #[test]
    fn test_shader_material_frame_uniform_setter_updates_seed_register() {
        let mut shader = ShaderMaterial::passthrough_ret(0, 0, 0).with_frame_i32_reg(Some(6));
        shader.set_frame_counter(42);
        assert_eq!(shader.seed_regs.get_i32(6), 42);
        shader.set_frame_counter(u32::MAX);
        assert_eq!(shader.seed_regs.get_i32(6), i32::MAX);
    }

    #[test]
    fn test_shader_material_resolution_uniform_setter_updates_seed_register() {
        let mut shader = ShaderMaterial::passthrough_ret(0, 0, 0).with_resolution_v2_reg(Some(7));
        shader.set_resolution_cells(80.0, 24.0);
        assert_eq!(shader.seed_regs.get_v2(7), vec2(80.0, 24.0));
        shader.set_resolution_cells(0.0, -5.0);
        assert_eq!(shader.seed_regs.get_v2(7), vec2(1.0, 1.0));
    }

    #[test]
    fn test_shader_material_near_far_uniform_setters_update_seed_registers() {
        let mut shader = ShaderMaterial::passthrough_ret(0, 0, 0)
            .with_near_f32_reg(Some(13))
            .with_far_f32_reg(Some(14));
        shader.set_near_clip_distance(0.25);
        shader.set_far_clip_distance(500.0);
        assert_eq!(shader.seed_regs.get_f32(13), 0.25);
        assert_eq!(shader.seed_regs.get_f32(14), 500.0);
    }

    #[test]
    fn test_write_per_pixel_inputs_writes_primitive_id_to_default_i32_reg_zero() {
        // `ShaderInputBinding::default()` mirrors the TTSL `RegisterAllocatorPass`, which
        // pins `tt_PrimitiveID` to i32 reg 0 (explicit allocator special-case in
        // `compiler.py`); `material_id` lives in the adjacent reserved shadow slot at i32 reg 1.
        let bind = ShaderInputBinding::default();
        assert_eq!(bind.primitive_id_i32_reg, 0);
        assert_eq!(bind.material_id_i32_reg, 1);

        let mut pixinfo = PixInfo::new();
        pixinfo.primitive_id = 42;
        pixinfo.material_id = 7;
        let mut regs = Registers::new();
        let depth_cell: DepthBufferCell<f32, 2> = DepthBufferCell::new();
        super::write_per_pixel_inputs_to_registers(&bind, &pixinfo, &depth_cell, 0, &mut regs);
        assert_eq!(regs.i32_[bind.primitive_id_i32_reg], 42);
        assert_eq!(regs.i32_[bind.material_id_i32_reg], 7);
    }

    #[test]
    fn test_write_per_pixel_inputs_sets_tt_view_pos_v3_register() {
        let bind = ShaderInputBinding::default();
        assert_eq!(bind.view_pos_v3_reg, 3);
        let mut pixinfo = PixInfo::new();
        pixinfo.view_pos = vec3(1.0, 2.0, -5.0);
        let mut regs = Registers::new();
        let depth_cell: DepthBufferCell<f32, 2> = DepthBufferCell::new();
        super::write_per_pixel_inputs_to_registers(&bind, &pixinfo, &depth_cell, 0, &mut regs);
        assert_eq!(regs.v3[bind.view_pos_v3_reg], vec3(1.0, 2.0, -5.0));
    }

    #[test]
    fn test_write_per_pixel_inputs_sets_tt_normal_v3_register() {
        let bind = ShaderInputBinding::default();
        assert_eq!(bind.normal_v3_reg, 2);
        let mut pixinfo = PixInfo::new();
        pixinfo.normal = vec3(0.25, 0.5, 0.75);
        let mut regs = Registers::new();
        let depth_cell: DepthBufferCell<f32, 2> = DepthBufferCell::new();
        super::write_per_pixel_inputs_to_registers(&bind, &pixinfo, &depth_cell, 0, &mut regs);
        assert_eq!(regs.v3[bind.normal_v3_reg], vec3(0.25, 0.5, 0.75));
    }

    #[test]
    fn test_write_per_pixel_inputs_sets_tt_front_facing_register() {
        let bind = ShaderInputBinding {
            front_facing_bool_reg: Some(14),
            ..ShaderInputBinding::default()
        };
        let mut pixinfo = PixInfo::new();
        pixinfo.front_facing = false;
        let mut regs = Registers::new();
        regs.bool_[14] = true;
        let depth_cell: DepthBufferCell<f32, 2> = DepthBufferCell::new();
        super::write_per_pixel_inputs_to_registers(&bind, &pixinfo, &depth_cell, 0, &mut regs);
        assert!(!regs.bool_[14]);

        pixinfo.front_facing = true;
        super::write_per_pixel_inputs_to_registers(&bind, &pixinfo, &depth_cell, 0, &mut regs);
        assert!(regs.bool_[14]);
    }

    #[test]
    fn test_write_per_pixel_inputs_sets_tt_frag_depth_register() {
        let bind = ShaderInputBinding {
            frag_depth_f32_reg: Some(5),
            ..ShaderInputBinding::default()
        };
        let mut depth_cell: DepthBufferCell<f32, 2> = DepthBufferCell::new();
        depth_cell.depth[0] = 0.375;
        depth_cell.depth[1] = 0.625;
        let pixinfo = PixInfo::new();
        let mut regs = Registers::new();
        regs.f32_[5] = -1.0;
        super::write_per_pixel_inputs_to_registers(&bind, &pixinfo, &depth_cell, 0, &mut regs);
        assert_eq!(regs.f32_[5], 0.375);
        super::write_per_pixel_inputs_to_registers(&bind, &pixinfo, &depth_cell, 1, &mut regs);
        assert_eq!(regs.f32_[5], 0.625);
    }

    #[test]
    fn test_write_per_pixel_inputs_sets_tt_line_coord_register() {
        let bind = ShaderInputBinding {
            line_coord_f32_reg: Some(6),
            ..ShaderInputBinding::default()
        };
        let depth_cell: DepthBufferCell<f32, 2> = DepthBufferCell::new();
        let mut pixinfo = PixInfo::new();
        pixinfo.line_coord = 0.625;
        let mut regs = Registers::new();
        regs.f32_[6] = -1.0;
        super::write_per_pixel_inputs_to_registers(&bind, &pixinfo, &depth_cell, 0, &mut regs);
        assert_eq!(regs.f32_[6], 0.625);
    }

    #[test]
    fn test_write_per_pixel_inputs_sets_tt_point_coord_register() {
        let bind = ShaderInputBinding {
            point_coord_v2_reg: Some(7),
            ..ShaderInputBinding::default()
        };
        let depth_cell: DepthBufferCell<f32, 2> = DepthBufferCell::new();
        let mut pixinfo = PixInfo::new();
        pixinfo.point_coord = vec2(0.25, 0.75);
        let mut regs = Registers::new();
        regs.v2[7] = vec2(-1.0, -1.0);
        super::write_per_pixel_inputs_to_registers(&bind, &pixinfo, &depth_cell, 0, &mut regs);
        assert_eq!(regs.v2[7], vec2(0.25, 0.75));
    }

    #[test]
    fn test_shader_material_default_glyph_is_used_when_shader_returns_zero() {
        let mut canvas_cell = CanvasCell::default();
        let depth_cell: DepthBufferCell<f32, 2> = DepthBufferCell::new();
        let pixinfo = PixInfo::new();
        let primitive_element = PrimitiveElements::Triangle3D(PTriangle3D::zero());
        let texture_buffer: TextureBuffer<16> = TextureBuffer::new(1);
        let uv_buffer: UVBuffer<f32> = UVBuffer::new(4);

        let shader = ShaderMaterial::passthrough_ret(0, 0, 0).with_default_glyph(Some(219));
        shader.render_mat(
            &mut canvas_cell,
            &depth_cell,
            0,
            &pixinfo,
            &primitive_element,
            &texture_buffer,
            &uv_buffer,
        );
        assert_eq!(canvas_cell.glyph, 219);
    }

    /// Two consecutive invocations on the same OS thread with the same `(shader, material_id)`
    /// must still apply the second pixel's inputs (TLS fast path after post-execute seed restore).
    #[test]
    fn test_shader_material_tls_cache_preserves_per_pixel_inputs() {
        let depth_cell: DepthBufferCell<f32, 2> = DepthBufferCell::new();
        let primitive_element = PrimitiveElements::Triangle3D(PTriangle3D::zero());
        let texture_buffer: TextureBuffer<16> = TextureBuffer::new(1);
        let uv_buffer: UVBuffer<f32> = UVBuffer::new(4);

        let mut regs_a = Registers::new();
        regs_a.v4[0] = vec4(0.5, 0.25, 0.0, 1.0);
        regs_a.v4[1] = vec4(0.25, 0.75, 0.0, 1.0);
        let shader = ShaderMaterial::passthrough_ret(0, 1, 1)
            .with_seed_registers(ShaderSeedRegisters::from_registers(regs_a));

        let mut pix_a = PixInfo::new();
        pix_a.material_id = 1;

        let mut pix_b = PixInfo::new();
        pix_b.material_id = 1;

        let mut cell_a = CanvasCell::default();
        let mut cell_b = CanvasCell::default();
        shader.render_mat(
            &mut cell_a,
            &depth_cell,
            0,
            &pix_a,
            &primitive_element,
            &texture_buffer,
            &uv_buffer,
        );
        shader.render_mat(
            &mut cell_b,
            &depth_cell,
            0,
            &pix_b,
            &primitive_element,
            &texture_buffer,
            &uv_buffer,
        );

        assert_eq!(cell_a.front_color, Color::new(128, 64, 0, 255));
        assert_eq!(cell_a.back_color, Color::new(64, 192, 0, 255));
        assert_eq!(cell_a.glyph, 1);

        assert_eq!(cell_b.front_color, Color::new(128, 64, 0, 255));
        assert_eq!(cell_b.back_color, Color::new(64, 192, 0, 255));
        assert_eq!(cell_b.glyph, 1);
    }

    /// TLS seed cache must miss after uniforms change. Production relies on
    /// [`super::bump_material_apply_generation`] each full-buffer apply; here we force a miss with
    /// [`super::test_only_force_tls_shader_cache_miss`] (parallel unit tests share a global generation
    /// counter and would race otherwise).
    #[test]
    fn test_tls_seed_cache_miss_sees_updated_uniforms() {
        let depth_cell: DepthBufferCell<f32, 2> = DepthBufferCell::new();
        let pixinfo = PixInfo::new();
        let primitive_element = PrimitiveElements::Triangle3D(PTriangle3D::zero());
        let texture_buffer: TextureBuffer<16> = TextureBuffer::new(1);
        let uv_buffer: UVBuffer<f32> = UVBuffer::new(4);

        let mut regs = Registers::new();
        regs.v4[7] = vec4(0.2, 0.4, 0.6, 1.0);
        regs.i32_[9] = 99;
        let mut shader = ShaderMaterial::passthrough_ret(7, 7, 9)
            .with_seed_registers(ShaderSeedRegisters::from_registers(regs));

        let mut cell = CanvasCell::default();
        let generation = || MATERIAL_APPLY_GENERATION.load(Ordering::Relaxed);
        // A test that starts a pass on another thread in between makes the second call a
        // miss: only two calls of the same generation show the cache.
        loop {
            let started_at = generation();
            shader.seed_regs.set_v4(7, vec4(0.2, 0.4, 0.6, 1.0));
            super::test_only_force_tls_shader_cache_miss();
            shader.render_mat(
                &mut cell,
                &depth_cell,
                0,
                &pixinfo,
                &primitive_element,
                &texture_buffer,
                &uv_buffer,
            );
            let first = cell.front_color;
            assert_eq!(first, Color::new(51, 102, 153, 255));

            shader.seed_regs.set_v4(7, vec4(0.0, 1.0, 0.0, 1.0));
            shader.render_mat(
                &mut cell,
                &depth_cell,
                0,
                &pixinfo,
                &primitive_element,
                &texture_buffer,
                &uv_buffer,
            );
            if generation() == started_at {
                assert_eq!(first, cell.front_color);
                break;
            }
        }

        super::test_only_force_tls_shader_cache_miss();
        shader.render_mat(
            &mut cell,
            &depth_cell,
            0,
            &pixinfo,
            &primitive_element,
            &texture_buffer,
            &uv_buffer,
        );
        assert_eq!(cell.front_color, Color::new(0, 255, 0, 255));
    }
}
