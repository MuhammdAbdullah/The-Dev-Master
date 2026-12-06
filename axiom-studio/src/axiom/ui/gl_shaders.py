"""GLSL source for the GPU viewport, as plain strings built by functions so they can be checked without a GL context. Two programs: `shaded` (smooth per-vertex normals, hemispheric ambient + key light + fill light, per-vertex colour with alpha) and `flat` (one colour; used for edge lines, hidden-line fill and the ground shadow). Desktop GL uses GLSL 1.20; OpenGL ES gets GLSL ES 1.00 with precision qualifiers."""  # module purpose

SHADED_UNIFORMS = ("u_mvp", "u_off", "u_light", "u_fill")  # uniforms the shaded program needs
FLAT_UNIFORMS = ("u_mvp", "u_off", "u_colour", "u_shadow", "u_ground")  # uniforms the flat program needs
SHADED_ATTRIBUTES = ("a_pos", "a_nrm", "a_col")  # vertex attributes of the shaded program
FLAT_ATTRIBUTES = ("a_pos",)  # vertex attributes of the flat program

_HEADER_DESKTOP = "#version 120\n"  # desktop GL 2.1 (compatibility profile)
_HEADER_ES = "precision highp float;\n"  # OpenGL ES 2


def _header(gles: bool) -> str:  # version line or precision line
    return _HEADER_ES if gles else _HEADER_DESKTOP  # per API


def shaded_vertex(gles: bool = False) -> str:  # vertex shader of the shaded program
    return _header(gles) + """
attribute vec3 a_pos;
attribute vec3 a_nrm;
attribute vec4 a_col;
uniform mat4 u_mvp;
uniform vec3 u_off;
varying vec3 v_n;
varying vec4 v_col;
void main() {
    v_n = a_nrm;
    v_col = a_col;
    gl_Position = u_mvp * vec4(a_pos + u_off, 1.0);
}
"""  # model-space normal, so the light direction stays in model coordinates


def shaded_fragment(gles: bool = False) -> str:  # fragment shader of the shaded program
    return _header(gles) + """
uniform vec3 u_light;
uniform vec3 u_fill;
varying vec3 v_n;
varying vec4 v_col;
void main() {
    vec3 n = normalize(v_n);
    if (!gl_FrontFacing) n = -n;
    float key = max(dot(n, normalize(u_light)), 0.0);
    float fill = max(dot(n, normalize(u_fill)), 0.0);
    float sky = 0.5 + 0.5 * n.z;
    float ambient = 0.30 + 0.14 * sky;
    float shade = clamp(ambient + 0.58 * key + 0.16 * fill, 0.0, 1.15);
    gl_FragColor = vec4(v_col.rgb * shade, v_col.a);
}
"""  # lambert key light, opposite fill light, sky/ground ambient (a cheap stand-in for ambient occlusion)


def flat_vertex(gles: bool = False) -> str:  # vertex shader of the flat program
    return _header(gles) + """
attribute vec3 a_pos;
uniform mat4 u_mvp;
uniform vec3 u_off;
uniform float u_shadow;
uniform vec3 u_ground;
void main() {
    vec3 p = a_pos + u_off;
    if (u_shadow > 0.5) p = vec3(p.x + u_ground.x, p.y + u_ground.y, u_ground.z);
    gl_Position = u_mvp * vec4(p, 1.0);
}
"""  # u_shadow squashes the model onto the ground plane (xy shift, height)


def flat_fragment(gles: bool = False) -> str:  # fragment shader of the flat program
    return _header(gles) + """
uniform vec4 u_colour;
void main() {
    gl_FragColor = u_colour;
}
"""  # one colour


def light_vectors(light_dir) -> tuple[tuple[float, float, float], tuple[float, float, float]]:  # key light and fill light directions (towards the light, model coordinates)
    x, y, z = (float(v) for v in light_dir)  # key
    return (x, y, z), (-x, -y, 0.35 * abs(z) + 0.2)  # fill comes from the other side and a little from above
