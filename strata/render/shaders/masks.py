"""GLSL for layer compositing step 3: mask base and mask effects."""
from .lib import BLEND, COLOR, GENERATOR, HEADER, MESHU, NOISE, PROJ

# 3) masks: base (painted mask x legacy generator), then one pass per mask effect
MASK_BASE_FS = HEADER + NOISE + MESHU + GENERATOR + """
uniform sampler2D u_maskTex;
uniform int u_hasMask;
uniform sampler2D u_pos, u_nrm, u_ao, u_curv, u_thick;
in vec2 v_uv; out vec4 o;
void main() {
    float m = u_hasMask == 1 ? texture(u_maskTex, v_uv).r : 1.0;
    if (u_gKind > 0) {
        vec3 P = texture(u_pos, v_uv).xyz;
        vec3 N = normalize(texture(u_nrm, v_uv).xyz + 1e-6);
        m *= genValue(P, N, texture(u_ao, v_uv).r, texture(u_curv, v_uv).r, texture(u_thick, v_uv).r);
    }
    o = vec4(m, m, m, 1.0);
}
"""

MASK_EFFECT_FS = HEADER + NOISE + COLOR + BLEND + MESHU + GENERATOR + PROJ + """
uniform sampler2D u_prev;
uniform sampler2D u_pos, u_nrm, u_ao, u_curv, u_thick, u_id, u_part, u_hbake;
uniform sampler2D u_map;          // fill image / anchor / blurred mask
uniform sampler2D u_partLUT;
uniform int u_kind;   // 1 fill 2 generator 3 levels 4 invert 5 color select 6 anchor 7 mesh map 8 threshold 9 texture 10 part filter
uniform int u_blend;
uniform float u_opacity;
uniform float u_value;
uniform int u_hasMap;
uniform int u_comp;               // anchor: -1 luminance, else component
uniform int u_meshMap;
uniform vec3 u_lvIn;
uniform vec2 u_lvOut;
uniform vec3 u_colors[8];
uniform int u_nColors;
uniform float u_tol, u_hard;
uniform vec2 u_th;                // threshold level, softness
uniform int u_microNormal;
uniform float u_fx_width, u_fx_threshold, u_fx_placement, u_fx_blur, u_fx_profile;
uniform float u_fx_direction, u_fx_curve, u_fx_strength, u_fx_tiling, u_fx_noise, u_fx_image;
uniform float u_fx_count, u_fx_length, u_fx_scale, u_fx_seed, u_fx_columns, u_fx_rows;
uniform float u_fx_pattern, u_fx_rotation, u_fx_flip, u_fx_offset, u_fx_variation;
float fxRand(vec2 cell, float salt) {
    return fract(sin(dot(cell,vec2(12.9898,78.233))+salt+u_fx_seed*17.31)*43758.5453);
}
uniform float u_heightDetail, u_microStrength, u_bevelRadius;
in vec2 v_uv; out vec4 o;
float lv(float x) {
    x = clamp((x - u_lvIn.x) / max(u_lvIn.y - u_lvIn.x, 1e-5), 0.0, 1.0);
    x = pow(x, 1.0 / max(u_lvIn.z, 1e-3));
    return mix(u_lvOut.x, u_lvOut.y, x);
}
void main() {
    float prev = texture(u_prev, v_uv).r;
    vec3 P = texture(u_pos, v_uv).xyz;
    vec3 N = normalize(texture(u_nrm, v_uv).xyz + 1e-6);
    float v = 0.0;
    bool isOp = false;
    if (u_kind == 1) v = u_hasMap == 1 ? projSample(u_map, v_uv, P, N).r : u_value;
    else if (u_kind == 2) {
        float curvature = texture(u_curv, v_uv).r;
        if (u_microNormal == 1) {
            vec2 stepUV = 1.0 / vec2(textureSize(u_map, 0));
            // Encoded tangent normals remain vectors. Their local divergence
            // adds convex/concave response to the existing baked curvature.
            float dx = texture(u_map, v_uv + vec2(stepUV.x, 0)).r
                     - texture(u_map, v_uv - vec2(stepUV.x, 0)).r;
            float dy = texture(u_map, v_uv + vec2(0, stepUV.y)).g
                     - texture(u_map, v_uv - vec2(0, stepUV.y)).g;
            curvature = clamp(curvature + (dx + dy) * u_microStrength, 0.0, 1.0);
        }
        if (u_heightDetail != 0.) {
            vec2 px = 1./vec2(textureSize(u_partLUT,0));
            float h = texture(u_partLUT,v_uv)[u_comp];
            float neighbors = texture(u_partLUT,v_uv+vec2(px.x,0))[u_comp]
                            + texture(u_partLUT,v_uv-vec2(px.x,0))[u_comp]
                            + texture(u_partLUT,v_uv+vec2(0,px.y))[u_comp]
                            + texture(u_partLUT,v_uv-vec2(0,px.y))[u_comp];
            curvature = clamp(curvature + (4.*h-neighbors)*u_heightDetail,0.,1.);
        }
        v = genValue(P, N, texture(u_ao, v_uv).r, curvature, texture(u_thick, v_uv).r);
    }
    else if (u_kind == 3) { v = lv(prev); isOp = true; }
    else if (u_kind == 4) { v = 1.0 - prev; isOp = true; }
    else if (u_kind == 5) {
        vec3 c = texture(u_id, v_uv).rgb;
        for (int i = 0; i < 8; i++) {
            if (i >= u_nColors) break;
            float d = distance(c, u_colors[i]);
            float t = max(u_tol, 1e-3);
            v = max(v, 1.0 - smoothstep(t * u_hard, t, d));
        }
    }
    else if (u_kind == 6) {
        vec4 a = texture(u_map, v_uv);
        v = u_comp < 0 ? luma(a.rgb) : a[u_comp];
    }
    else if (u_kind == 7) {
        int k = u_meshMap;
        if (k == 0) v = texture(u_ao, v_uv).r;
        else if (k == 1) v = texture(u_curv, v_uv).r;
        else if (k == 2) v = texture(u_thick, v_uv).r;
        else if (k <= 5) v = (P[k - 3] - u_bmin[k - 3]) / max(u_bmax[k - 3] - u_bmin[k - 3], 1e-5);
        else if (k <= 8) v = N[k - 6] * 0.5 + 0.5;
        else if (k == 9) v = luma(texture(u_id, v_uv).rgb);
        else v = texture(u_hbake, v_uv).r;
        v = lv(v);
    }
    else if (u_kind == 8) { v = smoothstep(u_th.x - u_th.y, u_th.x + u_th.y + 1e-5, prev); isOp = true; }
    else if (u_kind == 9) { v = texture(u_map, v_uv).r; isOp = true; }
    else if (u_kind == 17) { v = clamp(.5+prev-texture(u_map,v_uv).r,0.,1.); isOp=true; }
    else if (u_kind == 16) {
        vec2 uv = v_uv * round(vec2(u_fx_columns,u_fx_rows));
        vec2 cell = floor(uv);
        vec2 q = fract(uv)-0.5-u_fx_offset*(vec2(fxRand(cell,1.),fxRand(cell,2.))-.5);
        float a = (fxRand(cell,3.)-.5)*6.283185*u_fx_rotation;
        q = mat2(cos(a),sin(a),-sin(a),cos(a))*q;
        if (fxRand(cell,4.) < u_fx_flip) q.x *= -1.;
        q /= max(.001,u_fx_scale*(1.-u_fx_variation*fxRand(cell,5.)));
        float d = max(abs(q.x),abs(q.y))*2.;
        v = d>1. ? 0. : u_fx_pattern<.5 ? 1.-d : u_fx_pattern<1.5 ? 1. :
            (u_hasMap != 0 ? texture(u_map,q+.5).r : 0.);
        if (u_fx_pattern>2.5) {
            vec2 p = q*vec2(1.24,1.);
            float r = length(p);
            float phase = u_fx_pattern<3.5 ? length(q-vec2(.1,-.9))*220. :
                          r*235.+3.*sin(p.y*10.)+2.*p.x;
            v = (1.-smoothstep(.32,.5,r))*smoothstep(-.3,.3,sin(phase));
        }
    }
    else if (u_kind == 15) {
        vec2 uv = fract(v_uv*u_fx_scale);
        v = 0.;
        // A scratch adds nothing (smoothstep reaches exactly 1) unless |t| <= .5 and
        // d < width, i.e. within half its length plus width plus its curve
        // (<= .5*.25*.35*|length|) of its centre; rotation keeps that distance.
        // Skipping scratches beyond it, with a rounding margin, leaves v unchanged.
        // Non-positive widths keep the full evaluation (smoothstep edges collapse).
        float reach = (.5*max(.001,u_fx_length)+u_fx_width+.04375*abs(u_fx_length))*1.01+1e-5;
        bool cull = u_fx_width > 0.;
        for(int i=0;i<128;i++){
            if(float(i)>=round(u_fx_count)) break;
            vec2 id = vec2(i,1);
            vec2 q = uv-vec2(fxRand(id,1.),fxRand(id,2.));
            if(cull && dot(q,q) > reach*reach) continue;
            float a = fxRand(id,3.)*3.14159;
            q = mat2(cos(a),sin(a),-sin(a),cos(a))*q;
            float t = q.x/max(.001,u_fx_length);
            if(abs(t)>.5) continue;
            float d = abs(q.y-(fxRand(id,4.)-.5)*t*t*u_fx_length*.35);
            v = max(v,1.-smoothstep(0.,u_fx_width*(1.-3.9*t*t),d));
        }
    }
    else if (u_kind == 14) {
        vec2 uv = v_uv*u_fx_tiling;
        vec2 delta = vec2(0.);
        for(int i=0;i<2;i++){
            vec2 p = uv+vec2(i)*.371;
            vec2 f = smoothstep(vec2(0.),vec2(1.),fract(p));
            vec2 c = floor(p);
            float n = mix(mix(fxRand(c,1.),fxRand(c+vec2(1,0),1.),f.x),
                          mix(fxRand(c+vec2(0,1),1.),fxRand(c+1.,1.),f.x),f.y);
            delta[i] = (n-.5)*u_fx_noise;
            if(u_hasMap != 0){
                vec2 b = u_fx_blur/vec2(textureSize(u_map,0));
                float sum = 0.;
                for(int j=-1;j<=1;j++) for(int k=-1;k<=1;k++)
                    sum += texture(u_map,fract(p+vec2(j,k)*b)).r;
                delta[i] += (sum/9.-.5)*u_fx_image;
            }
        }
        vec2 pixel = 1./vec2(textureSize(u_prev,0));
        v = texture(u_prev,clamp(v_uv+delta*u_fx_strength*pixel,.5*pixel,1.-.5*pixel)).r;
        isOp = true;
    }
    else if (u_kind == 12 || u_kind == 13) {
        bool outline = u_kind == 13;
        float threshold = outline ? u_fx_threshold : .5;
        // Radius is in texture pixels. Eight rays bound the sampling cost.
        float radius = clamp(u_bevelRadius, 0.0, 32.0);
        if(outline) radius = min(33.,ceil(u_fx_width+u_fx_blur)+1.);
        bool inside = prev >= threshold;
        float distanceToEdge = radius;
        vec2 texel = 1.0 / vec2(textureSize(u_prev, 0));
        for (int ray = 0; ray < 8; ray++) {
            float angle = float(ray) * 0.7853981634;
            vec2 direction = vec2(cos(angle), sin(angle));
            for (int step = 1; step <= 32; step++) {
                float distance = float(step) - 0.5;
                if (distance >= min(radius, distanceToEdge)) break;
                vec2 uv = clamp(v_uv + direction * texel * float(step), texel * 0.5, 1.0 - texel * 0.5);
                if ((texture(u_prev, uv).r >= threshold) != inside) {
                    distanceToEdge = distance;
                    break;
                }
            }
        }
        float signedDistance = inside ? distanceToEdge : -distanceToEdge;
        v = radius > 0.0 ? smoothstep(-radius, radius, signedDistance) : prev;
        if(outline) {
            float w = u_fx_placement == 0. ? .5*u_fx_width : u_fx_width;
            float feather = max(.001,u_fx_blur);
            v = 1.-smoothstep(w-feather,w+feather,distanceToEdge);
            if((inside && u_fx_placement == 2.) || (!inside && u_fx_placement == 1.)) v = 0.;
            v = pow(v,u_fx_profile);
        } else if(radius>0.) {
            if(u_fx_direction == 1.) v = smoothstep(0.,radius,signedDistance);
            if(u_fx_direction == 2.) v = smoothstep(-radius,0.,signedDistance);
            v = pow(v,u_fx_curve);
        }
        isOp = true;
    }
    else if (u_kind == 11) {v=prev*texture(u_map,v_uv).b;isOp=true;}
    else if (u_kind == 10) {
        int part = int(texture(u_part, v_uv).r + 0.5);
        v = prev * texelFetch(u_partLUT, ivec2(clamp(part, 0, 1023), 0), 0).r;
        isOp = true;
    }
    float r = isOp && u_blend == 0 ? v : clamp(blendScalar(prev, v, u_blend), 0.0, 1.0);
    if (u_blend == 7) r = prev;
    float m = mix(prev, r, u_opacity);
    o = vec4(m, m, m, 1.0);
}
"""
