"""GLSL for layer compositing steps 1-2: layer content and content effects."""
from .lib import BLEND, COLOR, HEADER, MESHU, NOISE, PROJ

# --------------------------------------------------------------------------- layer compositing
# 1) evaluate a layer's content into T0-T4
CONTENT_FS = HEADER + NOISE + MESHU + PROJ + """
uniform sampler2D u_s0, u_s1, u_s2, u_s3, u_s4, u_s5, u_s6;   // paint textures or fill maps (C R M H N E O)
uniform sampler2D u_prev0, u_prev1, u_prev2, u_prev3;
uniform sampler2D u_pos, u_nrm;
uniform sampler2D u_authored;uniform int u_ribbon;
uniform int u_type;            // 0 fill, 1 paint
uniform int u_hasMap[7];
uniform int u_pass[7];         // passthrough: take the channel from the stack below
uniform vec3 u_color, u_normal, u_emissive;
uniform float u_rough, u_metal, u_height, u_opac;
uniform float u_var, u_bump, u_varScale;
uniform vec3 u_seed;
in vec2 v_uv;
layout(location=0) out vec4 o0;
layout(location=1) out vec4 o1;
layout(location=2) out vec4 o2;
layout(location=3) out vec4 o3;
layout(location=4) out vec4 o4;
float un(vec4 t) { return t.g > 1e-4 ? t.r / t.g : 0.0; }
void main() {
    vec2 materialUV=u_ribbon==1?texture(u_authored,v_uv).rg:v_uv;
    vec3 P = texture(u_pos, v_uv).xyz;
    vec3 N = normalize(texture(u_nrm, v_uv).xyz + 1e-6);
    vec3 col, nm, em; float ro, me, he, op;
    float cC, cR, cM, cH, cN, cE, cO;
    if (u_type == 0) {
        vec3 q = P / u_meshSize * u_varScale * 5.0 + u_seed * 11.0;
        float n1 = 0.5, n2 = 0.5, n3 = 0.5;
        if (u_var > 0.0) { n1 = fbm(q); n2 = fbm(q * 1.7 + 4.2); }
        if (u_bump > 0.0) n3 = fbm(q * 3.1 + 9.1);
        col = u_hasMap[0] == 1 ? projSample(u_s0, materialUV, P, N).rgb : u_color;
        ro = u_hasMap[1] == 1 ? projSample(u_s1, materialUV, P, N).r : u_rough;
        me = u_hasMap[2] == 1 ? projSample(u_s2, materialUV, P, N).r : u_metal;
        he = u_hasMap[3] == 1 ? projSample(u_s3, materialUV, P, N).r : u_height;
        nm = u_hasMap[4] == 1 ? projSample(u_s4, materialUV, P, N).rgb : u_normal;
        em = u_hasMap[5] == 1 ? projSample(u_s5, materialUV, P, N).rgb : u_emissive;
        op = u_hasMap[6] == 1 ? projSample(u_s6, materialUV, P, N).r : u_opac;
        col = clamp(col * (1.0 + (n1 - 0.5) * u_var * 2.0), 0.0, 1.0);
        ro = clamp(ro + (n2 - 0.5) * u_var, 0.0, 1.0);
        he = clamp(he + (n3 - 0.5) * u_bump, 0.0, 1.0);
        cC = cR = cM = cH = cN = cE = cO = 1.0;
    } else {
        vec4 c = texture(u_s0, v_uv), n = texture(u_s4, v_uv), e = texture(u_s5, v_uv);
        vec4 r = texture(u_s1, v_uv), m = texture(u_s2, v_uv), h = texture(u_s3, v_uv), o = texture(u_s6, v_uv);
        cC = clamp(c.a, 0.0, 1.0); cN = clamp(n.a, 0.0, 1.0); cE = clamp(e.a, 0.0, 1.0);
        cR = clamp(r.g, 0.0, 1.0); cM = clamp(m.g, 0.0, 1.0); cH = clamp(h.g, 0.0, 1.0); cO = clamp(o.g, 0.0, 1.0);
        col = cC > 1e-4 ? c.rgb / c.a : vec3(0.0);
        nm = cN > 1e-4 ? n.rgb / n.a : vec3(0.5, 0.5, 1.0);
        em = cE > 1e-4 ? e.rgb / e.a : vec3(0.0);
        ro = un(r); me = un(m); op = cO > 1e-4 ? un(o) : 1.0;
        he = cH > 1e-4 ? un(h) : 0.5;
    }
    if (u_pass[0] + u_pass[1] + u_pass[2] + u_pass[3] + u_pass[4] + u_pass[5] + u_pass[6] > 0) {
        vec4 a0 = texture(u_prev0, v_uv), a1 = texture(u_prev1, v_uv);
        vec4 a2 = texture(u_prev2, v_uv), a3 = texture(u_prev3, v_uv);
        if (u_pass[0] == 1) { col = a0.rgb; cC = 1.0; }
        if (u_pass[1] == 1) { ro = a1.r; cR = 1.0; }
        if (u_pass[2] == 1) { me = a1.g; cM = 1.0; }
        if (u_pass[3] == 1) { he = a1.b; cH = 1.0; }
        if (u_pass[4] == 1) { nm = a3.rgb; cN = 1.0; }
        if (u_pass[5] == 1) { em = a2.rgb; cE = 1.0; }
        if (u_pass[6] == 1) { op = a1.a; cO = 1.0; }
    }
    o0 = vec4(col, cC); o1 = vec4(ro, me, he, op); o2 = vec4(em, cE); o3 = vec4(nm, cN);
    o4 = vec4(cR, cM, cH, cO);
}
"""

# 2) content effects operate on T0-T4 (ping-pong)
CONTENT_EFFECT_FS = HEADER + COLOR + BLEND + """
uniform sampler2D u_t0, u_t1, u_t2, u_t3, u_t4;
uniform sampler2D u_b0, u_b1, u_b2, u_b3, u_b4;      // blurred copy (kind 4)
uniform int u_kind;          // 1 hsl, 2 levels, 3 invert, 4 blur mix, 5 brightness/contrast
uniform int u_channel;       // CHANNELS index, -1 = all
uniform float u_opacity;
uniform vec3 u_hsl;          // hue shift (turns), saturation, lightness (-1..1)
uniform int u_target;        // hsl: 0 colour, 1 emissive
uniform int u_effectBlend;
uniform vec3 u_lvIn;         // in_lo, in_hi, gamma
uniform vec2 u_lvOut;
uniform vec2 u_bc;           // brightness, contrast
in vec2 v_uv;
layout(location=0) out vec4 o0;
layout(location=1) out vec4 o1;
layout(location=2) out vec4 o2;
layout(location=3) out vec4 o3;
layout(location=4) out vec4 o4;
vec3 lv(vec3 x) {
    x = clamp((x - u_lvIn.x) / max(u_lvIn.y - u_lvIn.x, 1e-5), 0.0, 1.0);
    x = pow(x, vec3(1.0 / max(u_lvIn.z, 1e-3)));
    return mix(vec3(u_lvOut.x), vec3(u_lvOut.y), x);
}
vec3 bc(vec3 x) { return clamp((x - 0.5) * (1.0 + u_bc.y) + 0.5 + u_bc.x, 0.0, 1.0); }
vec3 op3(vec3 x) {
    if (u_kind == 2) return lv(x);
    if (u_kind == 3) return 1.0 - x;
    if (u_kind == 5) return bc(x);
    return x;
}
float op1(float x) { return op3(vec3(x)).x; }
bool on(int c) { return u_channel < 0 || u_channel == c; }
void main() {
    vec4 t0 = texture(u_t0, v_uv), t1 = texture(u_t1, v_uv), t2 = texture(u_t2, v_uv);
    vec4 t3 = texture(u_t3, v_uv), t4 = texture(u_t4, v_uv);
    vec4 r0 = t0, r1 = t1, r2 = t2, r3 = t3, r4 = t4;
    if (u_kind == 1) {
        vec3 c = u_target == 0 ? t0.rgb : t2.rgb;
        vec3 h = rgb2hsv(c);
        h.x = fract(h.x + u_hsl.x);
        h.y = clamp(h.y * (1.0 + u_hsl.y), 0.0, 1.0);
        vec3 rgb = hsv2rgb(h);
        rgb = u_hsl.z >= 0.0 ? mix(rgb, vec3(1.0), u_hsl.z) : rgb * (1.0 + u_hsl.z);
        if (u_target == 0) r0.rgb = rgb; else r2.rgb = rgb;
    } else if (u_kind == 6) {
        vec3 c=texture(u_b0,v_uv).rgb;
        if(on(0))r0.rgb=c;
        if(on(1))r1.r=c.r;
        if(on(2))r1.g=c.r;
        if(on(3))r1.b=c.r;
        if(on(4))r3.rgb=c;
        if(on(5))r2.rgb=c;
        if(on(6))r1.a=c.r;
    } else if (u_kind == 4) {
        vec4 b0 = texture(u_b0, v_uv), b1 = texture(u_b1, v_uv), b2 = texture(u_b2, v_uv);
        vec4 b3 = texture(u_b3, v_uv), b4 = texture(u_b4, v_uv);
        if (on(0)) r0 = vec4(b0.rgb, t0.a);
        if (on(1)) r1.r = b1.r;
        if (on(2)) r1.g = b1.g;
        if (on(3)) r1.b = b1.b;
        if (on(4)) r3 = vec4(b3.rgb, t3.a);
        if (on(5)) r2 = vec4(b2.rgb, t2.a);
        if (on(6)) r1.a = b1.a;
        if (u_channel < 0) { r0.a = b0.a; r2.a = b2.a; r3.a = b3.a; r4 = b4; }
    } else {
        if (on(0)) r0.rgb = op3(t0.rgb);
        if (on(1)) r1.r = op1(t1.r);
        if (on(2)) r1.g = op1(t1.g);
        if (on(3)) r1.b = op1(t1.b);
        if (on(4) && u_kind == 3) r3.rgb = vec3(1.0 - t3.r, 1.0 - t3.g, t3.b);
        if (on(5)) r2.rgb = op3(t2.rgb);
        if (on(6)) r1.a = op1(t1.a);
    }
    if (u_effectBlend == 7) { r0=t0; r1=t1; r2=t2; r3=t3; }
    else if (u_effectBlend != 0) {
        bool allCh = u_kind != 1 && u_channel < 0;
        if (u_kind == 1 ? u_target == 0 : (allCh || u_channel == 0)) r0.rgb = blendMode(t0.rgb, r0.rgb, u_effectBlend);
        if (u_kind != 1) {
            if (allCh || u_channel == 1) r1.r = blendScalar(t1.r,r1.r,u_effectBlend);
            if (allCh || u_channel == 2) r1.g = blendScalar(t1.g,r1.g,u_effectBlend);
            if (allCh || u_channel == 3) r1.b = blendScalar(t1.b,r1.b,u_effectBlend);
            if (allCh || u_channel == 6) r1.a = blendScalar(t1.a,r1.a,u_effectBlend);
            if (allCh || u_channel == 4) r3.rgb = blendNormal(t3.rgb, r3.rgb, u_effectBlend, 1.0);
        }
        if (u_kind == 1 ? u_target == 1 : (allCh || u_channel == 5)) r2.rgb = blendMode(t2.rgb, r2.rgb, u_effectBlend);
    }
    o0 = mix(t0, r0, u_opacity); o1 = mix(t1, r1, u_opacity); o2 = mix(t2, r2, u_opacity);
    o3 = mix(t3, r3, u_opacity); o4 = mix(t4, r4, u_opacity);
}
"""
