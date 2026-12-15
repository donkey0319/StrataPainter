"""Shared GLSL snippets: header, noise, colour, blend modes, mesh uniforms, generators, projection."""

HEADER = "#version 330 core\n"

NOISE = """
float hash13(vec3 p) {
    p = fract(p * 0.1031);
    p += dot(p, p.zyx + 31.32);
    return fract((p.x + p.y) * p.z);
}
float vnoise(vec3 p) {
    vec3 i = floor(p), f = fract(p);
    vec3 u = f * f * (3.0 - 2.0 * f);
    float a = hash13(i), b = hash13(i + vec3(1,0,0)), c = hash13(i + vec3(0,1,0)), d = hash13(i + vec3(1,1,0));
    float e = hash13(i + vec3(0,0,1)), f1 = hash13(i + vec3(1,0,1)), g = hash13(i + vec3(0,1,1)), h = hash13(i + vec3(1,1,1));
    return mix(mix(mix(a,b,u.x), mix(c,d,u.x), u.y), mix(mix(e,f1,u.x), mix(g,h,u.x), u.y), u.z);
}
float fbm(vec3 p) {
    float s = 0.0, a = 0.5;
    for (int i = 0; i < 5; i++) { s += a * vnoise(p); p = p * 2.03 + vec3(17.1, 3.7, 9.2); a *= 0.5; }
    return s / 0.96875;
}
float cellular(vec3 p) {
    vec3 i = floor(p), f = fract(p);
    float d = 1e9;
    for (int z = -1; z <= 1; z++) for (int y = -1; y <= 1; y++) for (int x = -1; x <= 1; x++) {
        vec3 g = vec3(x, y, z);
        vec3 o = vec3(hash13(i + g), hash13(i + g + 17.31), hash13(i + g + 41.17));
        d = min(d, length(g + o - f));
    }
    return d;
}
"""

COLOR = """
vec3 toLin(vec3 c) { c = max(c, 0.0); return mix(c / 12.92, pow((c + 0.055) / 1.055, vec3(2.4)), step(0.04045, c)); }
vec3 toSrgb(vec3 c) { c = max(c, 0.0); return mix(c * 12.92, 1.055 * pow(c, vec3(1.0 / 2.4)) - 0.055, step(0.0031308, c)); }
vec3 rgb2hsv(vec3 c) {
    vec4 K = vec4(0.0, -1.0 / 3.0, 2.0 / 3.0, -1.0);
    vec4 p = mix(vec4(c.bg, K.wz), vec4(c.gb, K.xy), step(c.b, c.g));
    vec4 q = mix(vec4(p.xyw, c.r), vec4(c.r, p.yzx), step(p.x, c.r));
    float d = q.x - min(q.w, q.y);
    return vec3(abs(q.z + (q.w - q.y) / (6.0 * d + 1e-10)), d / (q.x + 1e-10), q.x);
}
vec3 hsv2rgb(vec3 c) {
    vec3 p = abs(fract(c.xxx + vec3(1.0, 2.0 / 3.0, 1.0 / 3.0)) * 6.0 - 3.0);
    return c.z * mix(vec3(1.0), clamp(p - 1.0, 0.0, 1.0), c.y);
}
float luma(vec3 c) { return dot(c, vec3(0.2126, 0.7152, 0.0722)); }
"""

# Painter blend modes (index = strata.layers.BLEND_MODES). a = bottom, b = top.
BLEND = """
vec3 bColorBurn(vec3 a, vec3 b) { return 1.0 - (1.0 - a) / max(b, 1e-4); }
vec3 bColorDodge(vec3 a, vec3 b) { return a / max(1.0 - b, 1e-4); }
vec3 blendMode(vec3 a, vec3 b, int m) {
    if (m == 1) return a * b;
    if (m == 2) return 1.0 - (1.0 - a) * (1.0 - b);
    if (m == 3) return mix(2.0 * a * b, 1.0 - 2.0 * (1.0 - a) * (1.0 - b), step(0.5, a));
    if (m == 4) return a + b;
    if (m == 8) return a - b;
    if (m == 9) return a / max(b, 1e-4);
    if (m == 10) return b / max(a, 1e-4);
    if (m == 11) return b - a;
    if (m == 12) return min(a, b);
    if (m == 13) return max(a, b);
    if (m == 14) return abs(a - b);
    if (m == 15) return a + b - 2.0 * a * b;
    if (m == 16) return a + b - 0.5;
    if (m == 17) return a + b - 1.0;
    if (m == 18) return bColorBurn(a, b);
    if (m == 19) return bColorDodge(a, b);
    if (m == 20) return (1.0 - 2.0 * b) * a * a + 2.0 * b * a;
    if (m == 21) return mix(2.0 * a * b, 1.0 - 2.0 * (1.0 - a) * (1.0 - b), step(0.5, b));
    if (m == 22) return mix(bColorBurn(a, 2.0 * b), bColorDodge(a, 2.0 * (b - 0.5)), step(0.5, b));
    if (m == 23) return a + 2.0 * b - 1.0;
    if (m == 24) return mix(min(a, 2.0 * b), max(a, 2.0 * (b - 0.5)), step(0.5, b));
    if (m >= 25 && m <= 28) {
        vec3 A = rgb2hsv(a), B = rgb2hsv(b);
        if (m == 25) return B.y < 1e-3 ? a : hsv2rgb(vec3(B.x, A.y, A.z));
        if (m == 26) return hsv2rgb(vec3(A.x, B.y, A.z));
        if (m == 27) return hsv2rgb(vec3(B.x, B.y, A.z));
        return hsv2rgb(vec3(A.x, A.y, B.z));
    }
    return b;   // Normal, Replace, Passthrough
}
float blendScalar(float a, float b, int m) {
    if (m >= 25 && m <= 28) return m == 28 ? b : a;
    return blendMode(vec3(a), vec3(b), m).x;
}
vec3 nDecode(vec3 c) { return normalize(c * 2.0 - 1.0); }
vec3 nEncode(vec3 n) { return n * 0.5 + 0.5; }
vec3 nWhiteout(vec3 a, vec3 b) { return normalize(vec3(a.xy + b.xy, a.z * b.z)); }
vec3 nRNM(vec3 base, vec3 det) {
    vec3 t = base + vec3(0.0, 0.0, 1.0);
    vec3 u = det * vec3(-1.0, -1.0, 1.0);
    return normalize(t * dot(t, u) / t.z - u);
}
// blend encoded normals, returns encoded
vec3 blendNormal(vec3 a, vec3 b, int m, float t) {
    vec3 A = nDecode(a), B = nDecode(b), R;
    if (m == 29) R = nWhiteout(A, B);
    else if (m == 30) R = nRNM(A, B);
    else if (m == 31) R = nRNM(B, A);
    else R = B;
    return nEncode(normalize(mix(A, R, t)));
}
"""

# mesh-wide uniforms used by generators and projections
MESHU = """
uniform float u_meshSize;
uniform vec3 u_bmin, u_bmax, u_center;
"""

# Procedural mask generators (index = strata.layers.GENERATORS)
GENERATOR = """
uniform int u_gKind;
uniform float u_gLevel, u_gSoft, u_gNoiseAmt, u_gNoiseScale;
uniform int u_gInvert, u_gAxis;
uniform float u_gAz, u_gEl;
uniform vec3 u_gSeed;
float genValue(vec3 P, vec3 N, float ao, float cv, float th) {
    int k = u_gKind;
    if (k == 0) return 1.0;
    float x = 0.0;
    vec3 q = P / u_meshSize * u_gNoiseScale;
    int ax = clamp(u_gAxis, 0, 2);
    if (k == 1) x = cv;
    else if (k == 2) x = clamp((1.0 - ao) * 1.3 + max(0.5 - cv, 0.0) * 1.6, 0.0, 1.0);
    else if (k == 3) x = 1.0 - ao;
    else if (k == 4) x = N.y * 0.5 + 0.5;
    else if (k == 5) x = (P.y - u_bmin.y) / max(u_bmax.y - u_bmin.y, 1e-5);
    else if (k == 6) x = fbm(q * 4.0 + u_gSeed * 7.0);
    else if (k == 7) x = th;
    else if (k == 8) x = (P[ax] - u_bmin[ax]) / max(u_bmax[ax] - u_bmin[ax], 1e-5);
    else if (k == 9) {
        vec3 L = vec3(cos(u_gEl) * sin(u_gAz), sin(u_gEl), cos(u_gEl) * cos(u_gAz));
        x = dot(N, L) * 0.5 + 0.5;
    }
    else if (k == 10) x = 1.0 - cv;
    else if (k == 11) x = N[ax] * 0.5 + 0.5;
    else if (k == 12) x = 1.0 - abs(fbm(q * 5.0 + u_gSeed * 5.0) * 2.0 - 1.0);
    else if (k == 13) x = 1.0 - cellular(q * 8.0 + u_gSeed * 3.0);
    if (k != 6 && k != 12 && k != 13)
        x += (fbm(q * 6.0 + u_gSeed * 13.0) - 0.5) * u_gNoiseAmt;
    float s = max(u_gSoft, 0.002);
    float g = smoothstep(u_gLevel - s, u_gLevel + s, x);
    if (u_gInvert == 1) g = 1.0 - g;
    return g;
}
"""

# Image projection for fill layers / fill effects
PROJ = """
uniform int u_projMode;
uniform vec2 u_projScale, u_projOffset;
uniform float u_projRot, u_projSharp;
uniform int u_projAxis,u_hasWarp,u_projClip;uniform mat3 u_projWarp;
uniform vec4 u_insideX,u_insideY;
vec2 projXf(vec2 t) {
    float c = cos(u_projRot), s = sin(u_projRot);
    t -= 0.5;
    t = vec2(c * t.x - s * t.y, s * t.x + c * t.y);
    t=t*u_projScale+0.5+u_projOffset;
    if(u_hasWarp==1){vec3 q=u_projWarp*vec3(t,1);t=q.xy/q.z;}
    vec2 low = max(vec2(0.),1.-abs(t*3.-1.));
    vec2 high = max(vec2(0.),1.-abs(t*3.-2.));
    vec4 weights = vec4(low.x*low.y,high.x*low.y,high.x*high.y,low.x*high.y);
    t -= vec2(dot(weights,u_insideX),dot(weights,u_insideY));
    return t;
}
vec2 axisPlane(vec3 q, int ax) { return ax == 0 ? q.zy : (ax == 1 ? q.xz : q.xy); }
vec4 projTex(sampler2D s,vec2 uv){if(u_projClip==1&&(any(lessThan(uv,vec2(0)))||any(greaterThan(uv,vec2(1)))))return vec4(0);return texture(s,uv);}
vec4 projTexGrad(sampler2D s,vec2 uv){if(u_projClip==1&&(any(lessThan(uv,vec2(0)))||any(greaterThan(uv,vec2(1)))))return vec4(0);return textureGrad(s,uv,vec2(0),vec2(0));}
vec4 projSample(sampler2D s, vec2 uv, vec3 P, vec3 N) {
    if (u_projMode == 0) return projTex(s, projXf(uv));
    vec3 q = (P - u_center) / u_meshSize;
    if (u_projMode == 1) {
        vec3 w = pow(abs(N) + 1e-5, vec3(u_projSharp));
        w /= w.x + w.y + w.z;
        return projTex(s, projXf(q.zy + 0.5)) * w.x + projTex(s, projXf(q.xz + 0.5)) * w.y
             + projTex(s, projXf(q.xy + 0.5)) * w.z;
    }
    if (u_projMode == 2) return projTex(s, projXf(axisPlane(q, u_projAxis) + 0.5));
    if (u_projMode == 3) {
        vec3 d = normalize(q + 1e-6);
        vec2 t = vec2(atan(d.z, d.x) / 6.2831853 + 0.5, asin(clamp(d.y, -1.0, 1.0)) / 3.14159265 + 0.5);
        return projTexGrad(s,projXf(t));
    }
    // cylindrical around the chosen axis
    vec3 r = u_projAxis == 0 ? q.yzx : (u_projAxis == 1 ? q.zxy : q.xyz);
    vec2 t = vec2(atan(r.y, r.x) / 6.2831853 + 0.5, r.z + 0.5);
    return projTexGrad(s,projXf(t));
}
"""
