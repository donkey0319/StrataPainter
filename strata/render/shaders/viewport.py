"""GLSL for the 3D viewport, picking, 2D view, symmetry guides and wireframes."""
from .lib import HEADER, NOISE

# --------------------------------------------------------------------------- viewport
SCENE_VS = HEADER + """
uniform mat4 u_vp;
uniform sampler2D u_texR;
uniform float u_displacementScale, u_heightMidlevel;
in vec3 in_pos; in vec3 in_nrm; in vec2 in_uv; in vec4 in_tan; in float in_curv; in vec2 in_part;
out vec3 v_pos; out vec3 v_nrm; out vec2 v_uv; out vec4 v_tan; out vec2 v_part;
void main() {
    v_pos = in_pos; v_nrm = in_nrm; v_uv = in_uv; v_tan = in_tan; v_part = in_part;
    if (u_displacementScale != 0.0) v_pos += normalize(in_nrm) * ((textureLod(u_texR, in_uv, 0.0).b - u_heightMidlevel) * u_displacementScale);
    gl_Position = u_vp * vec4(v_pos, 1.0);
}
"""

PICK_FS = HEADER + """
uniform int u_triOffset;
in vec3 v_pos; in vec3 v_nrm; in vec2 v_uv; in vec2 v_part;
layout(location=0) out vec4 o_pos;
layout(location=1) out vec4 o_nrm;
layout(location=2) out vec4 o_uv;
void main() {
    o_pos = vec4(v_pos, 1.0);
    o_nrm = vec4(normalize(v_nrm), 1.0);
    o_uv = vec4(v_uv, float(gl_PrimitiveID + u_triOffset), v_part.x);
}
"""

ENV = """
uniform float u_envRot;
uniform sampler2D u_envMap;
uniform int u_hasEnv;
uniform float u_envMaxLod;
const float PI = 3.14159265;
vec3 rotY(vec3 d, float a) { float c = cos(a), s = sin(a); return vec3(c*d.x + s*d.z, d.y, -s*d.x + c*d.z); }
vec2 equirect(vec3 d) { return vec2(atan(d.z, d.x) / (2.0 * PI) + 0.5, asin(clamp(d.y, -1.0, 1.0)) / PI + 0.5); }
// soft studio environment: sky gradient + two soft boxes, blurred by roughness
vec3 envColor(vec3 d, float r) {
    d = rotY(d, u_envRot);
    if (u_hasEnv == 1) return textureLod(u_envMap, equirect(d), r * u_envMaxLod).rgb;
    float t = d.y * 0.5 + 0.5;
    vec3 sky = mix(vec3(0.20, 0.19, 0.18), vec3(0.55, 0.58, 0.62), smoothstep(0.2, 0.9, t));
    sky = mix(sky, vec3(0.08, 0.075, 0.07), smoothstep(0.52, 0.0, t) * 0.8);
    float b = mix(0.002, 0.6, r * r);
    vec3 k1 = normalize(vec3(0.6, 0.55, 0.6)), k2 = normalize(vec3(-0.8, 0.25, -0.4));
    float s1 = smoothstep(0.975 - b, 0.975 + b * 0.3, dot(d, k1));
    float s2 = smoothstep(0.93 - b, 0.93 + b * 0.3, dot(d, k2));
    float w = 1.0 / (1.0 + r * 6.0);
    return sky + vec3(1.0, 0.97, 0.92) * s1 * 6.0 * w + vec3(0.7, 0.8, 1.0) * s2 * 2.0 * w;
}
vec3 envIrradiance(vec3 n) {
    n = rotY(n, u_envRot);
    if (u_hasEnv == 1) return textureLod(u_envMap, equirect(n), u_envMaxLod).rgb;
    vec3 up = vec3(0.46, 0.47, 0.5), down = vec3(0.1, 0.095, 0.09);
    vec3 k1 = normalize(vec3(0.6, 0.55, 0.6)), k2 = normalize(vec3(-0.8, 0.25, -0.4));
    return mix(down, up, n.y * 0.5 + 0.5) + vec3(0.5, 0.48, 0.46) * max(dot(n, k1), 0.0)
         + vec3(0.12, 0.14, 0.18) * max(dot(n, k2), 0.0);
}
"""

ALBEDO_VALIDATION = """
uniform float u_albedoThreshold;
uniform int u_linearAlbedo;
vec3 validateAlbedo(vec3 color) {
    vec3 encoded = color;
    if (u_linearAlbedo == 1) {
        encoded = mix(12.92 * color, 1.055 * pow(max(color, vec3(0.0)), vec3(1.0 / 2.4)) - 0.055,
                      step(vec3(0.0031308), color));
    }
    bool dark = max(max(encoded.r, encoded.g), encoded.b) < u_albedoThreshold;
    return dark ? vec3(1.0, 0.0, 1.0) : encoded;
}
"""

SCENE_FS = HEADER + ENV + NOISE + ALBEDO_VALIDATION + """
uniform sampler2D u_texC, u_texR, u_texN, u_ao, u_curv, u_maskPrev, u_texE, u_thick, u_id, u_pos, u_wnrm;
uniform sampler2D u_bakedNormal, u_bakedHeight;
uniform sampler2D u_specGloss, u_coat;
uniform int u_materialModel, u_hasCoat;
uniform float u_displacementScale;
uniform vec3 u_campos;
uniform int u_mode;   // strata.renderer.DISPLAY_MODES
uniform float u_exposure;
uniform int u_useAO;
uniform float u_heightAO,u_metalFloor;
uniform float u_emissiveIntensity;
uniform int u_alphaTest;
uniform vec3 u_bmin, u_bmax;
uniform int u_wire;
in vec3 v_pos; in vec3 v_nrm; in vec2 v_uv; in vec4 v_tan;
out vec4 o;

vec3 srgb2lin(vec3 c) { return pow(c, vec3(2.2)); }
vec3 aces(vec3 x) { return clamp((x * (2.51 * x + 0.03)) / (x * (2.43 * x + 0.59) + 0.14), 0.0, 1.0); }

void main() {
    vec3 Ng = normalize(v_nrm);
    if (u_displacementScale != 0.0) { vec3 dn=normalize(cross(dFdx(v_pos),dFdy(v_pos))); Ng=dot(dn,Ng)<0.0?-dn:dn; }
    vec3 T = normalize(v_tan.xyz - Ng * dot(Ng, v_tan.xyz));
    vec3 B = cross(Ng, T) * v_tan.w;
    vec3 tn = texture(u_texN, v_uv).xyz * 2.0 - 1.0;
    vec3 N = normalize(T * tn.x + B * tn.y + Ng * tn.z);
    vec4 c = texture(u_texC, v_uv);
    if (u_mode == 23) {
        vec3 reflectance = u_linearAlbedo == 1 ? c.rgb : srgb2lin(c.rgb);
        bool lowMetal = texture(u_texR,v_uv).g >= .5 && max(max(reflectance.r,reflectance.g),reflectance.b)<u_metalFloor;
        o = vec4(lowMetal ? vec3(0.,1.,1.) : validateAlbedo(c.rgb), 1.0);
        return;
    }
    vec4 rmh = texture(u_texR, v_uv);
    float ao = (u_useAO == 1 || u_mode == 7) ? texture(u_ao, v_uv).r : 1.0;
    if (u_heightAO>0. && (u_mode==0 || u_mode==7)) {
        vec2 px=1./vec2(textureSize(u_texR,0));
        float occlusion=0.;
        for(int i=0;i<8;i++){
            float a=float(i)*.78539816;
            vec2 d=vec2(cos(a),sin(a))*px;
            float rise=0.;
            for(int j=1;j<=4;j++)
                rise=max(rise,(texture(u_texR,v_uv+d*float(j)).b-rmh.b)/float(j));
            occlusion+=rise;
        }
        ao*=exp(-u_heightAO*occlusion/8.);
    }
    if (u_mode == 18) { o = vec4(N * 0.5 + 0.5, 1.0); return; }
    vec3 V = normalize(u_campos - v_pos);
    if (u_alphaTest == 1 && rmh.a < 0.5 && u_mode == 0) discard;

    if (u_mode == 1) { o = vec4(c.rgb, 1.0); return; }
    if (u_mode == 2) { o = vec4(vec3(rmh.r), 1.0); return; }
    if (u_mode == 3) { o = vec4(vec3(rmh.g), 1.0); return; }
    if (u_mode == 4) { o = vec4(vec3(rmh.b), 1.0); return; }
    if (u_mode == 5) { o = vec4(texture(u_texN, v_uv).rgb, 1.0); return; }
    if (u_mode == 6) { o = vec4(vec3(texture(u_maskPrev, v_uv).r), 1.0); return; }
    if (u_mode == 7) { o = vec4(vec3(ao), 1.0); return; }
    if (u_mode == 8) { o = vec4(vec3(texture(u_curv, v_uv).r), 1.0); return; }
    if (u_mode == 9) {
        vec2 g = floor(v_uv * 16.0);
        float k = mod(g.x + g.y, 2.0);
        vec3 col = mix(vec3(0.25), vec3(0.8), k) * mix(vec3(1.0, 0.6, 0.5), vec3(0.5, 0.7, 1.0), v_uv.x);
        o = vec4(col * (0.5 + 0.5 * max(dot(N, V), 0.0)), 1.0); return;
    }
    if (u_mode == 10) { o = vec4(texture(u_texE, v_uv).rgb, 1.0); return; }
    if (u_mode == 11) { o = vec4(vec3(rmh.a), 1.0); return; }
    if (u_mode == 12) { o = vec4(vec3(texture(u_thick, v_uv).r), 1.0); return; }
    if (u_mode == 13) { o = vec4(texture(u_id, v_uv).rgb, 1.0); return; }
    if (u_mode == 16) { o = vec4(texture(u_bakedNormal, v_uv).rgb, 1.0); return; }
    if (u_mode == 17) { o = vec4(vec3(texture(u_bakedHeight, v_uv).r), 1.0); return; }
    if (u_mode == 14) { o = vec4(normalize(texture(u_wnrm, v_uv).xyz) * 0.5 + 0.5, 1.0); return; }
    if (u_mode == 15) { o = vec4((texture(u_pos, v_uv).xyz - u_bmin) / max(u_bmax - u_bmin, vec3(1e-5)), 1.0); return; }

    vec3 albedo = srgb2lin(c.rgb);
    float rough = clamp(rmh.r, 0.04, 1.0), metal = clamp(rmh.g, 0.0, 1.0);
    vec3 F0 = mix(vec3(0.04), albedo, metal);
    vec4 sg = texture(u_specGloss, v_uv);
    vec2 coat = u_hasCoat == 1 ? texture(u_coat, v_uv).rg : vec2(0.0, 0.1);
    if (u_materialModel == 1) { F0 = clamp(sg.rgb, 0.0, 1.0); rough = clamp(1.0-sg.a, 0.04, 1.0); metal = 0.0; }
    if (u_mode == 19) { o=vec4(vec3(texture(u_bakedHeight,v_uv).r),1.0);return; }
    if (u_mode == 20) { o=vec4(F0,1.0);return; }
    if (u_mode == 21) { o=vec4(vec3(rough),1.0);return; }
    if (u_mode == 22) { o=vec4(coat,0.0,1.0);return; }
    float NoV = max(dot(N, V), 1e-4);

    // key light (GGX)
    vec3 L = normalize(rotY(vec3(0.5, 0.75, 0.45), -u_envRot));
    vec3 H = normalize(L + V);
    float NoL = max(dot(N, L), 0.0), NoH = max(dot(N, H), 0.0), VoH = max(dot(V, H), 0.0);
    float a = rough * rough, a2 = a * a;
    float D = a2 / (PI * pow(NoH * NoH * (a2 - 1.0) + 1.0, 2.0));
    float k = (rough + 1.0) * (rough + 1.0) / 8.0;
    float G = NoV / (NoV * (1.0 - k) + k) * NoL / (NoL * (1.0 - k) + k);
    vec3 F = F0 + (1.0 - F0) * pow(1.0 - VoH, 5.0);
    vec3 spec = D * G * F / max(4.0 * NoV * NoL, 1e-4);
    vec3 kd = (1.0 - F) * (1.0 - metal);
    vec3 direct = (kd * albedo / PI + spec) * NoL * vec3(3.4, 3.25, 3.05);
    if (u_hasEnv == 1) direct *= 0.0;

    // ambient (analytic environment BRDF approximation)
    vec4 c0 = vec4(-1, -0.0275, -0.572, 0.022), c1 = vec4(1, 0.0425, 1.04, -0.04);
    vec4 r = rough * c0 + c1;
    float a004 = min(r.x * r.x, exp2(-9.28 * NoV)) * r.x + r.y;
    vec2 AB = vec2(-1.04, 1.04) * a004 + r.zw;
    vec3 R = reflect(-V, N);
    vec3 ambSpec = envColor(R, rough) * (F0 * AB.x + AB.y);
    vec3 ambDiff = envIrradiance(N) * albedo * (1.0 - metal);
    float specOcc = clamp(pow(NoV + ao, exp2(-16.0 * rough - 1.0)) - 1.0 + ao, 0.0, 1.0);
    vec3 col = direct * mix(1.0, ao, 0.5) + ambDiff * ao + ambSpec * specOcc;
    if (coat.x > 0.0) {
        float cr=clamp(coat.y,0.04,1.0), ca=cr*cr, ca2=ca*ca;
        float cd=ca2/(PI*pow(NoH*NoH*(ca2-1.0)+1.0,2.0));
        float ck=(cr+1.0)*(cr+1.0)/8.0;
        float cg=NoV/(NoV*(1.0-ck)+ck)*NoL/(NoL*(1.0-ck)+ck);
        float cf=.04+.96*pow(1.0-VoH,5.0);
        float cv=.04+.96*pow(1.0-NoV,5.0);
        vec3 coatLight=envColor(R,cr)*cv;
        if(u_hasEnv==0) coatLight+=cd*cg*cf/max(4.0*NoV*NoL,1e-4)*NoL*vec3(3.4,3.25,3.05);
        col=col*(1.0-coat.x*cv)+coat.x*coatLight;
    }
    col += srgb2lin(texture(u_texE, v_uv).rgb) * u_emissiveIntensity;
    col = aces(col * u_exposure);
    o = vec4(pow(col, vec3(1.0 / 2.2)), 1.0);
}
"""

# 2D view: one texture-set channel laid flat in UV space, with a UV wireframe overlay
VIEW2D_VS = HEADER + """
uniform mat3 u_xf;          // uv -> clip
in vec3 in_pos; in vec3 in_nrm; in vec2 in_uv;
out vec2 v_uv;
void main() { v_uv = in_uv; vec3 p = u_xf * vec3(in_uv, 1.0); gl_Position = vec4(p.xy, 0.0, 1.0); }
"""
VIEW2D_FS = HEADER + """
uniform sampler2D u_tex;
uniform int u_comp;         // -1 rgb, else single component
uniform vec4 u_tint;
uniform int u_flat;
in vec2 v_uv; out vec4 o;
void main() {
    if (u_flat == 1) { o = u_tint; return; }
    vec4 t = texture(u_tex, v_uv);
    o = vec4(u_comp < 0 ? t.rgb : vec3(t[u_comp]), 1.0);
}
"""

BG_FS = HEADER + """
in vec2 v_uv; out vec4 o;
void main() {
    vec3 a = vec3(0.105, 0.11, 0.12), b = vec3(0.19, 0.2, 0.215);
    float v = smoothstep(0.0, 1.0, v_uv.y);
    float vig = 1.0 - 0.25 * length(v_uv - 0.5);
    o = vec4(mix(a, b, v) * vig, 1.0);
}
"""

SYMMETRY_GUIDE_VS = HEADER + """
uniform mat4 u_vp;
in vec3 in_pos;
out vec3 v_pos;
void main() {
    v_pos = in_pos;
    gl_Position = u_vp * vec4(in_pos, 1.0);
    gl_Position.z -= 0.00001 * gl_Position.w;
}
"""
SYMMETRY_GUIDE_FS = HEADER + """
uniform vec3 u_center;
uniform int u_axis;
uniform int u_radial;
uniform int u_copies;
in vec3 v_pos;
out vec4 o;
void main() {
    vec3 p = v_pos - u_center;
    float distance = p[u_axis];
    float width = fwidth(distance);
    if (u_radial == 1) {
        vec2 q = u_axis == 0 ? p.yz : (u_axis == 1 ? p.zx : p.xy);
        float angle = atan(q.y, q.x);
        float step = 6.28318530718 / float(u_copies);
        float boundary = floor(angle / step + 0.5) * step;
        vec2 normal = vec2(-sin(boundary), cos(boundary));
        distance = dot(q, normal);
        // Differentiate position to avoid seams where the nearest sector changes.
        width = abs(dot(dFdx(q), normal)) + abs(dot(dFdy(q), normal));
    }
    // Derivatives keep the surface guide about two pixels wide at any zoom.
    if (width < 1e-8) discard;
    float alpha = 1.0 - smoothstep(0.5, 1.5, abs(distance) / width);
    if (alpha <= 0.0) discard;
    o = vec4(1.0, 0.06, 0.04, alpha * 0.95);
}
"""

LINE_VS = HEADER + """
uniform mat4 u_vp;
in vec3 in_pos;
void main() { gl_Position = u_vp * vec4(in_pos, 1.0); }
"""
WIRE_VS = HEADER + """
uniform mat4 u_vp;
uniform vec3 u_campos;
uniform float u_bias;     // fraction of the distance to the camera to pull the vertex in (beats z-fighting)
in vec3 in_pos;
void main() { gl_Position = u_vp * vec4(in_pos + (u_campos - in_pos) * u_bias, 1.0); }
"""
LINE_FS = HEADER + """
uniform vec4 u_color;
out vec4 o;
void main() { o = u_color; }
"""
