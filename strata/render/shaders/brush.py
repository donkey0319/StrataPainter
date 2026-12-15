"""GLSL for brush dabs, paint/mask/smudge/clone tools and stroke application."""
from .lib import HEADER, NOISE

# --------------------------------------------------------------------------- brush
# Shared dab shape: where does a dab land in UV space, and how strongly.
BRUSH_LIB = NOISE + """
uniform vec3 u_hit;
uniform float u_radius;
uniform vec3 u_fT, u_fB, u_fN;      // tangent frame at the hit (T along the stamp's x)
uniform int u_uvView;
uniform vec2 u_uvScale, u_uvCenter;
uniform mat2 u_uvAxes;
uniform sampler2D u_uvCoverage;
uniform int u_align;                // 0 camera, 1 tangent wrap, 2 tangent planar, 3 uv
uniform vec2 u_hitUV;
uniform float u_radiusUV;
uniform vec2 u_rot;                 // cos, sin of the stamp angle
uniform mat4 u_vp;
uniform vec2 u_viewport;
uniform vec2 u_hitPx;
uniform float u_radiusPx;
uniform mat4 u_symInv;              // maps a symmetric copy back to the original stroke
uniform int u_occl;
uniform sampler2D u_pickPos;
uniform float u_tol;
uniform vec3 u_campos;
uniform float u_backCos;
uniform int u_full;                 // polygon fill: every rasterised texel, alpha 1
uniform sampler2D u_alpha;
uniform int u_hasAlpha, u_alphaInv;
uniform float u_hardness;
uniform sampler2D u_stencil;
uniform int u_hasStencil;
uniform mat3 u_stencilXf;
uniform int u_stencilTile;
uniform sampler2D u_quick;
uniform int u_hasQuick;
uniform float u_grain, u_grainScale, u_flow;
in vec3 v_pos; in vec3 v_nrm; in vec2 v_uv;
vec2 g_screen, g_stamp;
vec3 g_P;
bool tileUV(inout vec2 t, int mode) {
    bool tx = mode == 1 || mode == 3, ty = mode == 2 || mode == 3;
    if (tx) t.x = fract(t.x);
    if (ty) t.y = fract(t.y);
    return t.x >= 0.0 && t.y >= 0.0 && t.x <= 1.0 && t.y <= 1.0;
}
float dabAlpha() {
    vec3 P = (u_symInv * vec4(v_pos, 1.0)).xyz;
    vec3 N = normalize(mat3(u_symInv) * v_nrm);
    g_P = P;
    vec4 c = u_vp * vec4(P, 1.0);
    g_screen = c.w > 0.0 ? c.xy / c.w * 0.5 + 0.5 : vec2(-1.0);
    if (u_uvView == 1) {
        P = vec3(v_uv, 0.0); N = vec3(0.0, 0.0, 1.0); g_P = P;
        c = vec4(0.0, 0.0, 0.0, 1.0);
        g_screen = (transpose(u_uvAxes) * (v_uv - u_uvCenter)) / u_uvScale + 0.5;
        if (texture(u_uvCoverage, v_uv).r < 0.5) return -1.0;
    }
    g_stamp = v_uv;
    if (u_full == 1) return 1.0;
    vec3 D = P - u_hit;
    float d3 = length(D);
    if (d3 > u_radius * 3.0 || c.w <= 0.0) return -1.0;
    vec2 L;
    float a = 1.0;
    if (u_align == 0) L = (g_screen * u_viewport - u_hitPx) / u_radiusPx;
    else if (u_align == 3) L = (v_uv - u_hitUV) / u_radiusUV;
    else {
        vec2 t = vec2(dot(D, u_fT), dot(D, u_fB));
        if (u_align == 1) { float l = length(t); L = l > 1e-9 ? t / l * (d3 / u_radius) : vec2(0.0); }
        else { L = t / u_radius; a *= 1.0 - smoothstep(0.35, 1.0, abs(dot(D, u_fN)) / u_radius); }
    }
    L = vec2(u_rot.x * L.x + u_rot.y * L.y, -u_rot.y * L.x + u_rot.x * L.y);
    g_stamp = clamp(L * 0.5 + 0.5, 0.0, 1.0);
    if (u_hasAlpha == 1) {
        if (abs(L.x) >= 1.0 || abs(L.y) >= 1.0) return -1.0;
        float t = texture(u_alpha, L * 0.5 + 0.5).r;
        a *= u_alphaInv == 1 ? 1.0 - t : t;
    } else {
        float d = length(L);
        if (d >= 1.0) return -1.0;
        a *= 1.0 - smoothstep(u_hardness * 0.999, 1.0, d);
    }
    // The angle controls eligibility only. Fading flow here permanently
    // washes out paint on visible surfaces seen at a shallow angle.
    if (u_uvView == 0) {
        // Orthographic rays are parallel to the negative depth gradient.
        vec3 V = u_vp[0][3] == 0.0 && u_vp[1][3] == 0.0 && u_vp[2][3] == 0.0
            ? -transpose(mat3(u_vp))[2] : u_campos - P;
        if (dot(N, normalize(V)) < u_backCos) return -1.0;
    }
    if (u_occl == 1) {
        vec2 s = g_screen;
        if (s.x < 0.0 || s.y < 0.0 || s.x > 1.0 || s.y > 1.0) return -1.0;
        vec4 seen = texture(u_pickPos, s);
        if (seen.a < 0.5 || length(seen.xyz - P) > u_tol) return -1.0;
    }
    if (u_hasStencil == 1) {
        vec2 st = (u_stencilXf * vec3(g_screen * u_viewport, 1.0)).xy;
        a *= tileUV(st, u_stencilTile) ? texture(u_stencil, st).r : 0.0;
    }
    if (u_hasQuick == 1) a *= texture(u_quick, v_uv).r;
    if (u_grain > 0.0) a *= mix(1.0, smoothstep(0.35, 0.65, fbm(P * u_grainScale)), u_grain);
    return a * u_flow;
}
"""

# paint / erase into the 7-channel stroke buffer (or straight into a layer for polygon fill)
BRUSH_PAINT_FS = HEADER + BRUSH_LIB + """
uniform int u_en[7];
uniform vec3 u_color, u_normal, u_emissive;
uniform float u_rough, u_metal, u_height, u_opac;
uniform int u_projActive; // 0: constants, 1: screen projection, 2: brush maps
uniform int u_hasP[7];
uniform sampler2D u_p0, u_p1, u_p2, u_p3, u_p4, u_p5, u_p6;
uniform mat3 u_projXf;
uniform int u_projTile;
layout(location=0) out vec4 o0;
layout(location=1) out vec4 o1;
layout(location=2) out vec4 o2;
layout(location=3) out vec4 o3;
layout(location=4) out vec4 o4;
layout(location=5) out vec4 o5;
layout(location=6) out vec4 o6;
void main() {
    float a = dabAlpha();
    if (a <= 0.0) discard;
    vec3 col = u_color, nm = u_normal, em = u_emissive;
    float ro = u_rough, me = u_metal, he = u_height, op = u_opac;
    float colA = 1.0;
    if (u_projActive != 0) {
        vec2 t = g_stamp;
        if (u_projActive == 1) {
            t = (u_projXf * vec3(g_screen * u_viewport, 1.0)).xy;
            if (!tileUV(t, u_projTile)) discard;
        }
        if (u_hasP[0] == 1) { vec4 s = texture(u_p0, t); col = s.rgb; colA = s.a; }
        if (u_hasP[1] == 1) ro = texture(u_p1, t).r;
        if (u_hasP[2] == 1) me = texture(u_p2, t).r;
        if (u_hasP[3] == 1) he = texture(u_p3, t).r;
        if (u_hasP[4] == 1) nm = texture(u_p4, t).rgb;
        if (u_hasP[5] == 1) em = texture(u_p5, t).rgb;
        if (u_hasP[6] == 1) op = texture(u_p6, t).r;
    }
    o0 = vec4(col, float(u_en[0]) * a * colA);
    o1 = vec4(ro, 1.0, 0.0, float(u_en[1]) * a);
    o2 = vec4(me, 1.0, 0.0, float(u_en[2]) * a);
    o3 = vec4(he, 1.0, 0.0, float(u_en[3]) * a);
    o4 = vec4(nm, float(u_en[4]) * a);
    o5 = vec4(em, float(u_en[5]) * a);
    o6 = vec4(op, 1.0, 0.0, float(u_en[6]) * a);
}
"""

# single-channel targets: masks and the quick mask
BRUSH_MASK_FS = HEADER + BRUSH_LIB + """
uniform int u_direct;         // 0: write coverage into a stroke buffer; 1: write u_value (polygon fill)
uniform float u_value;
out vec4 o;
void main() {
    float a = dabAlpha();
    if (a <= 0.0) discard;
    o = u_direct == 1 ? vec4(u_value, u_value, u_value, 1.0) : vec4(a);
}
"""

# smudge / clone: pull texels from somewhere else on screen
SAMPLE_TOOL_FS = HEADER + BRUSH_LIB + """
uniform sampler2D u_cur;      // copy of the target texture before this dab
uniform sampler2D u_src;      // where to pull from (u_cur for smudge, stroke snapshot for clone)
uniform sampler2D u_pickUV;
uniform vec2 u_offsetPx;
out vec4 o;
void main() {
    float a = dabAlpha();
    if (a <= 0.0) discard;
    vec2 s2 = g_screen + u_offsetPx / u_viewport;
    if (u_uvView == 0 && (s2.x < 0.0 || s2.y < 0.0 || s2.x > 1.0 || s2.y > 1.0)) discard;
    vec2 suv;
    if (u_uvView == 1) {
        suv = u_uvAxes * ((s2 - 0.5) * u_uvScale) + u_uvCenter;
        if (any(lessThan(suv, vec2(0.0))) || any(greaterThan(suv, vec2(1.0))) || texture(u_uvCoverage, suv).r < 0.5) discard;
    } else {
        if (texture(u_pickPos, s2).a < 0.5) discard;
        suv = texture(u_pickUV, s2).xy;
    }
    o = mix(texture(u_cur, v_uv), texture(u_src, suv), clamp(a, 0.0, 1.0));
}
"""

# merge a stroke buffer into the layer: layer = snapshot (+) stroke x stroke opacity
STROKE_APPLY_FS = HEADER + """
uniform sampler2D u_s0, u_s1, u_s2, u_s3, u_s4, u_s5, u_s6;   // snapshot C R M H N E O
uniform sampler2D u_k0, u_k1, u_k2, u_k3, u_k4, u_k5, u_k6;   // stroke buffer
uniform float u_so;
uniform int u_erase;
in vec2 v_uv;
layout(location=0) out vec4 o0;
layout(location=1) out vec4 o1;
layout(location=2) out vec4 o2;
layout(location=3) out vec4 o3;
layout(location=4) out vec4 o4;
layout(location=5) out vec4 o5;
layout(location=6) out vec4 o6;
vec4 a4(sampler2D s, sampler2D k) {
    vec4 S = texture(s, v_uv), K = texture(k, v_uv);
    float c = clamp(K.a * u_so, 0.0, 1.0);
    return u_erase == 1 ? S * (1.0 - c) : S * (1.0 - c) + K * u_so;
}
vec4 a2(sampler2D s, sampler2D k) {
    vec4 S = texture(s, v_uv), K = texture(k, v_uv);
    float c = clamp(K.g * u_so, 0.0, 1.0);
    return u_erase == 1 ? vec4(S.rg * (1.0 - c), 0.0, 1.0) : vec4(S.rg * (1.0 - c) + K.rg * u_so, 0.0, 1.0);
}
void main() {
    o0 = a4(u_s0, u_k0); o1 = a2(u_s1, u_k1); o2 = a2(u_s2, u_k2); o3 = a2(u_s3, u_k3);
    o4 = a4(u_s4, u_k4); o5 = a4(u_s5, u_k5); o6 = a2(u_s6, u_k6);
}
"""

STROKE_APPLY_MASK_FS = HEADER + """
uniform sampler2D u_snap, u_stroke;
uniform float u_so, u_value;
in vec2 v_uv; out vec4 o;
void main() {
    float s = texture(u_snap, v_uv).r;
    float c = clamp(texture(u_stroke, v_uv).r * u_so, 0.0, 1.0);
    float m = mix(s, u_value, c);
    o = vec4(m, m, m, 1.0);
}
"""
