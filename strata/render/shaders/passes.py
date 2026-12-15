"""GLSL for full-screen utility passes (blit, copy, dilate, blur) and UV-space mesh passes."""
from .lib import COLOR, HEADER

# --------------------------------------------------------------------------- full-screen quad
FSQ_VS = HEADER + """
in vec2 in_pos;
out vec2 v_uv;
void main() { v_uv = in_pos * 0.5 + 0.5; gl_Position = vec4(in_pos, 0.0, 1.0); }
"""

BLIT_FS = HEADER + """
uniform sampler2D u_src;
in vec2 v_uv; out vec4 o;
void main() { o = texture(u_src, v_uv); }
"""

# copies up to four textures at once (accumulator snapshots)
COPY4_FS = HEADER + """
uniform sampler2D u_s0, u_s1, u_s2, u_s3;
in vec2 v_uv;
layout(location=0) out vec4 o0;
layout(location=1) out vec4 o1;
layout(location=2) out vec4 o2;
layout(location=3) out vec4 o3;
void main() {
    o0 = texture(u_s0, v_uv); o1 = texture(u_s1, v_uv); o2 = texture(u_s2, v_uv); o3 = texture(u_s3, v_uv);
}
"""

# value + coverage dilation (expands data one texel outwards per pass)
DILATE_FS = HEADER + """
uniform sampler2D u_src;
uniform sampler2D u_cov;
in vec2 v_uv;
layout(location=0) out vec4 o_val;
layout(location=1) out vec4 o_cov;
void main() {
    vec2 px = 1.0 / vec2(textureSize(u_src, 0));
    float c = texture(u_cov, v_uv).r;
    if (c > 0.5) { o_val = texture(u_src, v_uv); o_cov = vec4(1.0); return; }
    vec4 acc = vec4(0.0); float n = 0.0;
    for (int y = -1; y <= 1; y++) for (int x = -1; x <= 1; x++) {
        vec2 q = v_uv + vec2(x, y) * px;
        if (texture(u_cov, q).r > 0.5) { acc += texture(u_src, q); n += 1.0; }
    }
    if (n > 0.0) { o_val = acc / n; o_cov = vec4(1.0); }
    else { o_val = texture(u_src, v_uv); o_cov = vec4(0.0); }
}
"""

def dilate_set_fs(n):
    """DILATE_FS for n same-size textures at once: coverage is evaluated once per
    texel and each value output matches what DILATE_FS writes for that texture."""
    srcs = "".join(f"uniform sampler2D u_src{i};\nlayout(location={i}) out vec4 o_val{i};\n" for i in range(n))
    keep = "".join(f"o_val{i} = texture(u_src{i}, v_uv); " for i in range(n))
    zero = "".join(f"vec4 acc{i} = vec4(0.0); " for i in range(n))
    gather = "".join(f"acc{i} += texture(u_src{i}, q); " for i in range(n))
    average = "".join(f"o_val{i} = acc{i} / n; " for i in range(n))
    return HEADER + srcs + f"""
uniform sampler2D u_cov;
in vec2 v_uv;
layout(location={n}) out vec4 o_cov;
void main() {{
    vec2 px = 1.0 / vec2(textureSize(u_src0, 0));
    float c = texture(u_cov, v_uv).r;
    if (c > 0.5) {{ {keep}o_cov = vec4(1.0); return; }}
    {zero}float n = 0.0;
    for (int y = -1; y <= 1; y++) for (int x = -1; x <= 1; x++) {{
        vec2 q = v_uv + vec2(x, y) * px;
        if (texture(u_cov, q).r > 0.5) {{ {gather}n += 1.0; }}
    }}
    if (n > 0.0) {{ {average}o_cov = vec4(1.0); }}
    else {{ {keep}o_cov = vec4(0.0); }}
}}
"""


# separable gaussian blur, any texture
BLUR_FS = HEADER + """
uniform sampler2D u_src;
uniform vec2 u_dir;        // texel step
uniform float u_radius;    // texels
in vec2 v_uv; out vec4 o;
void main() {
    int n = int(clamp(ceil(u_radius), 1.0, 48.0));
    float sigma = max(u_radius * 0.5, 0.5);
    vec4 acc = texture(u_src, v_uv); float wsum = 1.0;
    for (int i = 1; i <= n; i++) {
        float w = exp(-0.5 * float(i * i) / (sigma * sigma));
        acc += (texture(u_src, v_uv + u_dir * float(i)) + texture(u_src, v_uv - u_dir * float(i))) * w;
        wsum += 2.0 * w;
    }
    o = acc / wsum;
}
"""

# --------------------------------------------------------------------------- mesh in UV space
UV_BRUSH_VS = HEADER + """
in vec2 in_pos;
out vec3 v_pos; out vec3 v_nrm; out vec2 v_uv;
void main() {
    v_uv = in_pos * 0.5 + 0.5;
    v_pos = vec3(v_uv, 0.0); v_nrm = vec3(0.0, 0.0, 1.0);
    gl_Position = vec4(in_pos, 0.0, 1.0);
}
"""

UV_VS = HEADER + """
in vec3 in_pos; in vec3 in_nrm; in vec2 in_uv; in vec4 in_tan; in float in_curv; in vec2 in_part; in vec4 in_vcol;
out vec3 v_pos; out vec3 v_nrm; out float v_curv; out vec2 v_uv; out vec2 v_part; out vec4 v_vcol; out vec4 v_tan;
void main() {
    v_pos = in_pos; v_nrm = in_nrm; v_curv = in_curv; v_uv = in_uv; v_part = in_part; v_vcol = in_vcol; v_tan = in_tan;
    gl_Position = vec4(in_uv * 2.0 - 1.0, 0.0, 1.0);
}
"""

BAKE_GEOM_FS = HEADER + COLOR + """
uniform int u_idSource;      // 0 vertex colour, 1 mesh part, 2 material
uniform int u_idGen;         // 0 random, 1 hue shift, 2 grayscale
in vec3 v_pos; in vec3 v_nrm; in float v_curv; in vec2 v_part; in vec4 v_vcol; in vec4 v_tan;
layout(location=0) out vec4 o_pos;
layout(location=1) out vec4 o_nrm;
layout(location=2) out vec4 o_curv;
layout(location=3) out vec4 o_cov;
layout(location=4) out vec4 o_id;
layout(location=5) out vec4 o_part;
layout(location=6) out vec4 o_tan;
vec3 idColor(float i) {
    if (u_idGen == 2) { float g = fract(i * 0.618034 + 0.13); return vec3(g); }
    if (u_idGen == 1) return hsv2rgb(vec3(fract(i * 0.618034), 0.75, 0.95));
    float h = fract(sin(i * 12.9898 + 78.233) * 43758.5453);
    float s = 0.55 + 0.45 * fract(sin(i * 4.1414) * 1234.5);
    return hsv2rgb(vec3(h, s, 0.9));
}
void main() {
    o_cov = vec4(1.0);
    o_pos = vec4(v_pos, 1.0);
    o_nrm = vec4(normalize(v_nrm), 1.0);
    o_curv = vec4(v_curv, v_curv, v_curv, 1.0);
    vec3 idc = u_idSource == 0 ? v_vcol.rgb : idColor(u_idSource == 1 ? v_part.x : v_part.y);
    o_id = vec4(idc, 1.0);
    o_part = vec4(v_part.x, v_part.y, 0.0, 1.0);
    o_tan = vec4(normalize(v_tan.xyz + 1e-9), v_tan.w < 0.0 ? -1.0 : 1.0);
}
"""
