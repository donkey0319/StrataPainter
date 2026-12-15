"""GLSL for layer compositing steps 4-5: blending, groups, normal from height, mask preview."""
from .lib import BLEND, COLOR, HEADER

# 4) blend layer content into the stack
BLEND_FS = HEADER + COLOR + BLEND + """
uniform sampler2D u_prev0, u_prev1, u_prev2, u_prev3;
uniform sampler2D u_t0, u_t1, u_t2, u_t3, u_t4;
uniform sampler2D u_mask;
uniform int u_mode[7];
uniform float u_chOp[7];       // layer opacity x channel opacity x enabled
in vec2 v_uv;
layout(location=0) out vec4 o0;
layout(location=1) out vec4 o1;
layout(location=2) out vec4 o2;
layout(location=3) out vec4 o3;
float alphaFor(int ch, float cov, float m) {
    if (u_mode[ch] == 7) return 0.0;
    if (u_mode[ch] == 5) return u_chOp[ch] * m;
    return cov * u_chOp[ch] * m;
}
vec3 colorBlend(vec3 a, vec3 b, int mode, float t, bool clampIt) {
    vec3 A = toLin(a), B = toLin(b);
    vec3 r = blendMode(A, B, mode);
    if (clampIt) r = clamp(r, 0.0, 1.0); else r = max(r, 0.0);
    return toSrgb(mix(A, r, t));
}
float scalarBlend(float a, float b, int mode, float t) {
    return mix(a, clamp(blendScalar(a, b, mode), 0.0, 1.0), t);
}
float heightBlend(float a, float b, int mode, float t) {
    if (mode == 4 || mode == 16) return a + (b - 0.5) * t;        // add: 0.5 is flat
    if (mode == 8) return a - (b - 0.5) * t;
    if (mode == 0 || mode == 5 || mode == 6) return mix(a, b, t);
    return mix(a, clamp(blendScalar(a, b, mode), 0.0, 1.0), t);
}
void main() {
    vec4 p0 = texture(u_prev0, v_uv), p1 = texture(u_prev1, v_uv), p2 = texture(u_prev2, v_uv), p3 = texture(u_prev3, v_uv);
    vec4 t0 = texture(u_t0, v_uv), t1 = texture(u_t1, v_uv), t2 = texture(u_t2, v_uv), t3 = texture(u_t3, v_uv), t4 = texture(u_t4, v_uv);
    float m = texture(u_mask, v_uv).r;
    float aC = alphaFor(0, t0.a, m), aR = alphaFor(1, t4.r, m), aM = alphaFor(2, t4.g, m), aH = alphaFor(3, t4.b, m);
    float aN = alphaFor(4, t3.a, m), aE = alphaFor(5, t2.a, m), aO = alphaFor(6, t4.a, m);
    vec3 c = aC > 0.0 ? colorBlend(p0.rgb, t0.rgb, u_mode[0], aC, true) : p0.rgb;
    float r = aR > 0.0 ? scalarBlend(p1.r, t1.r, u_mode[1], aR) : p1.r;
    float mt = aM > 0.0 ? scalarBlend(p1.g, t1.g, u_mode[2], aM) : p1.g;
    float h = aH > 0.0 ? heightBlend(p1.b, t1.b, u_mode[3], aH) : p1.b;
    float op = aO > 0.0 ? scalarBlend(p1.a, t1.a, u_mode[6], aO) : p1.a;
    vec3 e = aE > 0.0 ? colorBlend(p2.rgb, t2.rgb, u_mode[5], aE, false) : p2.rgb;
    vec3 n = aN > 0.0 ? blendNormal(p3.rgb, t3.rgb, u_mode[4], aN) : p3.rgb;
    o0 = vec4(c, 1.0); o1 = vec4(r, mt, h, op); o2 = vec4(e, 1.0); o3 = vec4(n, 1.0);
}
"""

# 5) merge a group's result back over what was below it
GROUP_FS = HEADER + COLOR + BLEND + """
uniform sampler2D u_save0, u_save1, u_save2, u_save3;
uniform sampler2D u_cur0, u_cur1, u_cur2, u_cur3;
uniform sampler2D u_mask;
uniform int u_mode[7];
uniform float u_chOp[7];
in vec2 v_uv;
layout(location=0) out vec4 o0;
layout(location=1) out vec4 o1;
layout(location=2) out vec4 o2;
layout(location=3) out vec4 o3;
float a(int ch, float m) { return u_mode[ch] == 7 ? 0.0 : u_chOp[ch] * m; }
float sb(float x, float y, int ch, float m) {
    int mode = u_mode[ch];
    float t = a(ch, m);
    if (mode == 0 || mode == 5 || mode == 6) return mix(x, y, t);
    return mix(x, blendScalar(x, y, mode), t);
}
void main() {
    vec4 s0 = texture(u_save0, v_uv), s1 = texture(u_save1, v_uv), s2 = texture(u_save2, v_uv), s3 = texture(u_save3, v_uv);
    vec4 c0 = texture(u_cur0, v_uv), c1 = texture(u_cur1, v_uv), c2 = texture(u_cur2, v_uv), c3 = texture(u_cur3, v_uv);
    float m = texture(u_mask, v_uv).r;
    vec3 col = toSrgb(mix(toLin(s0.rgb), clamp(blendMode(toLin(s0.rgb), toLin(c0.rgb), u_mode[0]), 0.0, 1.0), a(0, m)));
    vec3 em = toSrgb(mix(toLin(s2.rgb), max(blendMode(toLin(s2.rgb), toLin(c2.rgb), u_mode[5]), 0.0), a(5, m)));
    vec3 n = blendNormal(s3.rgb, c3.rgb, u_mode[4], a(4, m));
    o0 = vec4(col, 1.0);
    o1 = vec4(sb(s1.r, c1.r, 1, m), sb(s1.g, c1.g, 2, m), sb(s1.b, c1.b, 3, m), sb(s1.a, c1.a, 6, m));
    o2 = vec4(em, 1.0);
    o3 = vec4(n, 1.0);
}
"""

# final normal: normal channel combined with the normal derived from height (OpenGL convention, +Y up)
NORMAL_FROM_HEIGHT_FS = HEADER + COLOR + BLEND + """
uniform sampler2D u_rmh;
uniform sampler2D u_edges;
uniform int u_hasEdges;
uniform sampler2D u_nch;
uniform sampler2D u_baked;
uniform int u_hasNch, u_hasBaked;
uniform float u_strength;
in vec2 v_uv; out vec4 o;
float tileHeight(vec2 uv) {
    if (u_hasEdges == 1) {
        int edge = uv.x < 0.0 ? 0 : (uv.x >= 1.0 ? 1 : (uv.y < 0.0 ? 2 : (uv.y >= 1.0 ? 3 : -1)));
        if (edge >= 0) {
            vec2 sampleUV = vec2(clamp(edge < 2 ? uv.y : uv.x, 0.0, 1.0), (float(edge) + 0.5) / 4.0);
            vec2 value = texture(u_edges, sampleUV).rg;
            if (value.g > 0.5) return value.r;
        }
    }
    return texture(u_rmh, uv).b;
}
void main() {
    vec2 px = 1.0 / vec2(textureSize(u_rmh, 0));
    float l = tileHeight(v_uv - vec2(px.x, 0)), r = tileHeight(v_uv + vec2(px.x, 0));
    float d = tileHeight(v_uv - vec2(0, px.y)), u = tileHeight(v_uv + vec2(0, px.y));
    float s = u_strength * float(textureSize(u_rmh, 0).x) / 256.0;
    vec3 n = normalize(vec3((l - r) * s, (d - u) * s, 1.0));
    if (u_hasNch == 1) n = nWhiteout(nDecode(texture(u_nch, v_uv).rgb), n);
    if (u_hasBaked == 1) n = nWhiteout(nDecode(texture(u_baked, v_uv).rgb), n);
    o = vec4(n * 0.5 + 0.5, 1.0);
}
"""

MASK_PREVIEW_FS = HEADER + """
uniform sampler2D u_src;
in vec2 v_uv; out vec4 o;
void main() { float m = texture(u_src, v_uv).r; o = vec4(m, m, m, 1.0); }
"""
