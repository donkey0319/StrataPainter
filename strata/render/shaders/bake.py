"""GLSL for mesh-map baking: high-poly ray casting, conversion, curvature, depth, AO."""
from .lib import HEADER

# --------------------------------------------------------------------------- high-poly baking
RAYCAST_LIB = """
uniform sampler2D u_tpos, u_tnrm, u_tcol, u_cells, u_items;
uniform int u_W;
uniform ivec3 u_G;
uniform vec3 u_lo, u_hi, u_cell;
uniform int u_maxSteps;
uniform int u_ignoreBack;
ivec2 at(int i) { return ivec2(i % u_W, i / u_W); }
vec3 tpos(int i) { return texelFetch(u_tpos, at(i), 0).xyz; }
bool triHit(int t, vec3 O, vec3 D, float tmax, inout float best, out vec2 bc) {
    bc = vec2(0.0);
    vec3 v0 = tpos(3 * t), v1 = tpos(3 * t + 1), v2 = tpos(3 * t + 2);
    vec3 e1 = v1 - v0, e2 = v2 - v0;
    if (u_ignoreBack == 1 && dot(cross(e1, e2), D) > 0.0) return false;
    vec3 p = cross(D, e2);
    float det = dot(e1, p);
    if (abs(det) < 1e-14) return false;
    float inv = 1.0 / det;
    vec3 s = O - v0;
    float u = dot(s, p) * inv;
    if (u < -1e-6 || u > 1.000001) return false;
    vec3 q = cross(s, e1);
    float v = dot(D, q) * inv;
    if (v < -1e-6 || u + v > 1.000001) return false;
    float tt = dot(e2, q) * inv;
    if (tt < 0.0 || tt > tmax || tt >= best) return false;
    best = tt; bc = vec2(u, v);
    return true;
}
// nearest triangle along O + t*D, t in [0, tmax]; returns -1 on a miss
int castRay(vec3 O, vec3 D, float tmax, out float best, out vec2 bcOut) {
    best = 1e30; bcOut = vec2(0.0);
    int hit = -1;
    vec3 Dn = D + vec3(equal(D, vec3(0.0))) * 1e-12;
    vec3 invD = 1.0 / Dn;
    vec3 t0 = (u_lo - O) * invD, t1 = (u_hi - O) * invD;
    vec3 tmn = min(t0, t1), tmx = max(t0, t1);
    float tin = max(max(tmn.x, tmn.y), max(tmn.z, 0.0));
    float tout = min(min(tmx.x, tmx.y), min(tmx.z, tmax));
    if (tin > tout) return -1;
    vec3 p = O + D * tin;
    ivec3 c = clamp(ivec3(floor((p - u_lo) / u_cell)), ivec3(0), u_G - 1);
    ivec3 stp = ivec3(sign(D));
    vec3 nb = u_lo + (vec3(c) + max(vec3(stp), vec3(0.0))) * u_cell;
    vec3 tM = (nb - O) * invD;
    vec3 tD = abs(u_cell * invD);
    if (stp.x == 0) tM.x = 1e30;
    if (stp.y == 0) tM.y = 1e30;
    if (stp.z == 0) tM.z = 1e30;
    for (int s = 0; s < u_maxSteps; s++) {
        int ci = c.x + u_G.x * (c.y + u_G.y * c.z);
        vec2 fc = texelFetch(u_cells, at(ci), 0).rg;
        int f = int(fc.x + 0.5), n = int(fc.y + 0.5);
        for (int k = 0; k < n; k++) {
            int t = int(texelFetch(u_items, at(f + k), 0).r + 0.5);
            vec2 b;
            if (triHit(t, O, D, tmax, best, b)) { hit = t; bcOut = b; }
        }
        float tn = min(tM.x, min(tM.y, tM.z));
        if (hit >= 0 && best <= tn) break;
        if (tn > tout) break;
        if (tM.x <= tM.y && tM.x <= tM.z) { c.x += stp.x; tM.x += tD.x; }
        else if (tM.y <= tM.z) { c.y += stp.y; tM.y += tD.y; }
        else { c.z += stp.z; tM.z += tD.z; }
        if (any(lessThan(c, ivec3(0))) || any(greaterThanEqual(c, u_G))) break;
    }
    return hit;
}
"""

# cast from a cage above each low-poly texel down into the high poly
BAKE_RAY_SETUP = """
uniform sampler2D u_cage;
uniform int u_hasCage;
uniform sampler2D u_rayCorrection, u_distanceCorrection;
uniform int u_hasRayCorrection, u_hasDistanceCorrection;
uniform float u_front, u_rear;
in vec2 v_uv;
void projectionRay(vec4 P, vec3 n, out vec3 O, out vec3 direction, out float front, out float rear) {
    O = P.xyz + n * u_front;
    direction = n;
    front = u_front;
    if (u_hasCage == 1) {
        vec3 cage = texture(u_cage, v_uv).xyz;
        front = length(cage - P.xyz);
        direction = normalize(cage - P.xyz);
        O = cage;
    }
    rear = u_rear;
    if (u_hasRayCorrection == 1) {
        vec4 field = texture(u_rayCorrection, v_uv);
        vec3 corrected = field.rgb / max(field.a, 1e-6) * 2.0 - 1.0;
        if (length(corrected) > 1e-6) {
            vec3 blended = mix(direction, normalize(corrected), clamp(field.a, 0.0, 1.0));
            if (length(blended) > 1e-6) direction = normalize(blended);
        }
    }
    if (u_hasDistanceCorrection == 1) {
        vec2 field = texture(u_distanceCorrection, v_uv).rg;
        float multiplier = 1.0 + clamp(field.r / max(field.g, 1e-6) * 2.0 - 1.0, -1.0, 1.0) * clamp(field.g, 0.0, 1.0);
        front *= max(multiplier, 0.001);
        rear *= max(multiplier, 0.001);
    }
    if (u_hasRayCorrection == 1 || u_hasDistanceCorrection == 1) O = P.xyz + direction * front;
}
"""

CAGE_BLOCK_FS = HEADER + RAYCAST_LIB + BAKE_RAY_SETUP + """
uniform sampler2D u_pos, u_nrm; uniform float u_bias; out vec4 o;
void main(){vec4 P=texture(u_pos,v_uv); o=vec4(0); if(P.a<0.5)return;
vec3 n=normalize(texture(u_nrm,v_uv).xyz+1e-9), O, direction; float front, rear;
projectionRay(P,n,O,direction,front,rear); float best; vec2 bc;
int t=castRay(P.xyz+direction*u_bias,direction,max(front-2.0*u_bias,0.0),best,bc);
o=vec4(t>=0?1.0:0.0,0,0,1);}
"""

HP_RAY_FS = HEADER + RAYCAST_LIB + BAKE_RAY_SETUP + """
uniform sampler2D u_pos, u_nrm, u_part, u_cageBlocked; uniform int u_partID;
layout(location=0) out vec4 o_pos;
layout(location=1) out vec4 o_nrm;
layout(location=2) out vec4 o_info;
layout(location=3) out vec4 o_col;
void main() {
    if (u_partID >= 0 && int(texture(u_part, v_uv).r + 0.5) != u_partID) discard;
    vec4 P = texture(u_pos, v_uv);
    vec3 n = normalize(texture(u_nrm, v_uv).xyz + 1e-9);
    o_pos = P; o_nrm = vec4(n, 1.0); o_info = vec4(u_front, 0.0, 0.0, 1.0); o_col = vec4(0.0);
    if (P.a < 0.5) return;
    if (u_hasCage == 1 && texture(u_cageBlocked, v_uv).r > 0.5) {o_info.z=-2.0; return;}
    vec3 O, direction; float front, rear;
    projectionRay(P,n,O,direction,front,rear);
    float best; vec2 bc;
    int t = castRay(O, -direction, front + rear, best, bc);
    if (t < 0) return;
    float w = 1.0 - bc.x - bc.y;
    vec3 hn = texelFetch(u_tnrm, at(3 * t), 0).xyz * w + texelFetch(u_tnrm, at(3 * t + 1), 0).xyz * bc.x
            + texelFetch(u_tnrm, at(3 * t + 2), 0).xyz * bc.y;
    vec4 hc = texelFetch(u_tcol, at(3 * t), 0) * w + texelFetch(u_tcol, at(3 * t + 1), 0) * bc.x
            + texelFetch(u_tcol, at(3 * t + 2), 0) * bc.y;
    o_pos = vec4(O - direction * best, 1.0);
    o_nrm = vec4(normalize(hn + 1e-9), 1.0);
    o_info = vec4(u_hasCage == 1 || u_hasRayCorrection == 1 || u_hasDistanceCorrection == 1 ? u_front - dot(o_pos.xyz - P.xyz, n) : best, 1.0, float(t), 1.0);
    o_col = vec4(hc.rgb, 1.0);
}
"""

# high-poly normal -> tangent-space normal map (OpenGL), hit distance -> height map
HP_CONVERT_FS = HEADER + """
uniform sampler2D u_lnrm, u_tan, u_hnrm, u_info;
uniform float u_front, u_rear;
in vec2 v_uv;
layout(location=0) out vec4 o_tn;
layout(location=1) out vec4 o_h;
void main() {
    vec3 N = normalize(texture(u_lnrm, v_uv).xyz + 1e-9);
    vec4 Tw = texture(u_tan, v_uv);
    vec3 T = Tw.xyz - N * dot(N, Tw.xyz);
    T = length(T) > 1e-6 ? normalize(T) : normalize(cross(N, abs(N.y) < 0.9 ? vec3(0, 1, 0) : vec3(1, 0, 0)));
    vec3 B = cross(N, T) * (Tw.w < 0.0 ? -1.0 : 1.0);
    vec4 info = texture(u_info, v_uv);
    bool hit = info.y > 0.5;
    vec3 h = hit ? normalize(texture(u_hnrm, v_uv).xyz) : N;
    vec3 tn = normalize(vec3(dot(h, T), dot(h, B), dot(h, N)));
    o_tn = vec4(tn * 0.5 + 0.5, 1.0);
    float ht = hit ? 0.5 + (u_front - info.x) / max(u_front + u_rear, 1e-9) : 0.5;
    o_h = vec4(vec3(clamp(ht, 0.0, 1.0)), 1.0);
}
"""

# curvature detail from the baked normal map, added to the mesh curvature
CURV_FROM_NORMAL_FS = HEADER + """
uniform sampler2D u_nmap, u_curv;
uniform float u_strength;
in vec2 v_uv; out vec4 o;
void main() {
    vec2 px = 1.0 / vec2(textureSize(u_nmap, 0));
    float dx = texture(u_nmap, v_uv + vec2(px.x, 0)).x - texture(u_nmap, v_uv - vec2(px.x, 0)).x;
    float dy = texture(u_nmap, v_uv + vec2(0, px.y)).y - texture(u_nmap, v_uv - vec2(0, px.y)).y;
    float c = clamp(texture(u_curv, v_uv).r + (dx + dy) * u_strength, 0.0, 1.0);
    o = vec4(c, c, c, 1.0);
}
"""

DEPTH_VS = HEADER + """
uniform mat4 u_vp;
in vec3 in_pos;
void main() { gl_Position = u_vp * vec4(in_pos, 1.0); }
"""
DEPTH_FS = HEADER + "void main() {}\n"

# ambient occlusion + thickness from one orthographic depth map per direction
AO_ACCUM_FS = HEADER + """
uniform sampler2D u_pos;
uniform sampler2D u_nrm;
uniform sampler2D u_depth;
uniform mat4 u_vp;
uniform vec3 u_dir;        // direction towards the depth camera
uniform float u_bias;
uniform float u_dbias;
uniform float u_depthRange;     // far - near (orthographic)
uniform float u_aoMax;          // max occluder distance, 0 = unlimited
uniform float u_spreadCos;      // cos(spread angle)
uniform int u_ground;
uniform float u_groundY;
uniform float u_thickMax;
in vec2 v_uv;
layout(location=0) out vec4 o_ao;
layout(location=1) out vec4 o_th;
float depthAt(vec2 q) { return texture(u_depth, q).r; }
void main() {
    vec4 P = texture(u_pos, v_uv);
    if (P.a < 0.5) { o_ao = vec4(0.0); o_th = vec4(0.0); return; }
    vec3 n = normalize(texture(u_nrm, v_uv).xyz);
    float nd = dot(n, u_dir);
    o_ao = vec4(0.0); o_th = vec4(0.0);
    if (nd > 0.0 && nd >= u_spreadCos) {          // ambient occlusion (hemisphere around n)
        vec4 c = u_vp * vec4(P.xyz + n * u_bias, 1.0);
        vec3 q = c.xyz / c.w * 0.5 + 0.5;
        float vis = 0.0;
        vec2 ts = 1.0 / vec2(textureSize(u_depth, 0));
        for (int y = -1; y <= 1; y++) for (int x = -1; x <= 1; x++) {
            float d = depthAt(q.xy + vec2(x, y) * ts);
            bool occ = q.z - u_dbias > d;
            if (occ && u_aoMax > 0.0 && (q.z - d) * u_depthRange > u_aoMax) occ = false;
            vis += occ ? 0.0 : 1.0;
        }
        vis /= 9.0;
        if (u_ground == 1 && u_dir.y < -1e-3) {
            float t = (P.y - u_groundY) / -u_dir.y;
            if (t > 0.0 && (u_aoMax <= 0.0 || t < u_aoMax)) vis = 0.0;
        }
        o_ao = vec4(vis * nd, nd, 0.0, 1.0);
    }
    if (nd < 0.0) {                               // thickness: distance to where a ray along u_dir exits
        float w = -nd;
        vec4 c = u_vp * vec4(P.xyz - n * u_bias, 1.0);
        vec3 q = c.xyz / c.w * 0.5 + 0.5;
        float d = depthAt(q.xy);
        float dist = max(q.z - d, 0.0) * u_depthRange;
        o_th = vec4(clamp(dist / u_thickMax, 0.0, 1.0) * w, w, 0.0, 1.0);
    }
}
"""

AO_RESOLVE_FS = HEADER + """
uniform sampler2D u_acc;
uniform float u_empty;      // value where nothing accumulated
in vec2 v_uv; out vec4 o;
void main() {
    vec4 a = texture(u_acc, v_uv);
    float v = a.g > 0.0 ? a.r / a.g : u_empty;
    o = vec4(v, v, v, 1.0);
}
"""
