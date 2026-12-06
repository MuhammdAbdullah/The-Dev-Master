"""GLSL shaders for Axiom's 3D game views: ambient light, one sun with a filtered shadow map,
texture scrolling for moving belts, colour scale for selection and x-ray, glowing lamps.

Kept as Python strings so the installer needs no extra data files. GLSL 1.50 (OpenGL 3.2), which
every desktop GPU driver and Mesa support.
"""  # module purpose

VERTEX = """#version 150
// Axiom Studio scene shader (vertex): world lighting inputs for one sun with a shadow map
uniform mat4 p3d_ModelViewProjectionMatrix;  // object -> clip space
uniform mat4 p3d_ModelViewMatrix;  // object -> view space
uniform mat3 p3d_NormalMatrix;  // normals -> view space
uniform struct p3d_LightSourceParameters { vec4 color; vec4 position; sampler2DShadow shadowMap; mat4 shadowViewMatrix; } p3d_LightSource[1];  // the sun
in vec4 p3d_Vertex;  // position
in vec3 p3d_Normal;  // normal
in vec4 p3d_Color;  // vertex or node colour
in vec2 p3d_MultiTexCoord0;  // texture coordinate (zero when the mesh has none)
out vec3 v_normal;  // view-space normal
out vec3 v_pos;  // view-space position
out vec4 v_color;  // colour
out vec2 v_uv;  // texture coordinate
out vec4 v_shadow;  // position in the sun's shadow map
void main() {  // per vertex
  vec4 vpos = p3d_ModelViewMatrix * p3d_Vertex;  // view-space position
  gl_Position = p3d_ModelViewProjectionMatrix * p3d_Vertex;  // clip position
  v_pos = vpos.xyz;  // pass on
  v_normal = normalize(p3d_NormalMatrix * p3d_Normal);  // pass on
  v_color = p3d_Color;  // pass on
  v_uv = p3d_MultiTexCoord0;  // pass on
  v_shadow = p3d_LightSource[0].shadowViewMatrix * vpos;  // shadow map lookup coordinate
}
"""  # vertex shader source

FRAGMENT = """#version 150
// Axiom Studio scene shader (fragment): ambient + one sun with soft-edged shadows, colour scale for selection and x-ray
uniform struct p3d_LightSourceParameters { vec4 color; vec4 position; sampler2DShadow shadowMap; mat4 shadowViewMatrix; } p3d_LightSource[1];  // the sun
uniform vec4 p3d_ColorScale;  // node colour scale (selection tint, x-ray alpha)
uniform sampler2D p3d_Texture0;  // surface texture (white when none)
uniform float use_tex;  // 1 = multiply by the texture
uniform float shadows_on;  // 1 = use the shadow map
uniform vec2 uv_shift;  // texture scroll (moving belts)
uniform vec4 ambient;  // ambient light colour
uniform float glow;  // 1 = lamp: ignore lighting
in vec3 v_normal;  // view-space normal
in vec3 v_pos;  // view-space position
in vec4 v_color;  // colour
in vec2 v_uv;  // texture coordinate
in vec4 v_shadow;  // shadow lookup
out vec4 frag;  // result
void main() {  // per pixel
  vec4 base = v_color * p3d_ColorScale;  // surface colour
  if (use_tex > 0.5) base *= texture(p3d_Texture0, v_uv + uv_shift);  // textured surfaces
  vec3 n = normalize(v_normal);  // normal
  vec3 l = normalize(p3d_LightSource[0].position.xyz - v_pos * p3d_LightSource[0].position.w);  // direction to the sun
  float diff = max(dot(n, l), 0.0);  // Lambert
  float lit = 1.0;  // not shadowed
  if (shadows_on > 0.5) {  // 4-tap filtered shadow map
    vec2 px = vec2(1.0 / 2048.0);  // one texel
    lit = 0.0;  // sum
    for (int i = 0; i < 4; i++) {  // four taps
      vec2 o = vec2(i % 2 == 0 ? -0.75 : 0.75, i < 2 ? -0.75 : 0.75) * px * v_shadow.w;  // offset
      lit += textureProj(p3d_LightSource[0].shadowMap, v_shadow + vec4(o, -0.0015 * v_shadow.w, 0.0));  // tap (small bias against shadow acne)
    }
    lit *= 0.25;  // average
  }
  vec3 h = normalize(l + normalize(-v_pos));  // half vector
  float spec = pow(max(dot(n, h), 0.0), 32.0) * 0.15 * lit;  // small highlight
  vec3 col = base.rgb * (ambient.rgb + p3d_LightSource[0].color.rgb * diff * lit) + vec3(spec);  // lighting
  if (glow > 0.5) col = base.rgb;  // lamps shine on their own
  frag = vec4(col, base.a);  // out
}
"""  # fragment shader source


def make():  # compiled-on-first-use Panda3D shader object
    from panda3d.core import Shader  # shader class
    return Shader.make(Shader.SL_GLSL, VERTEX, FRAGMENT)  # GLSL pair
