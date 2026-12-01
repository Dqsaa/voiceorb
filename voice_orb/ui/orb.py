"""
The glowing energy orb (drawn by the GPU) and the speech bubble.

A see-through sphere with a few large, soft sheets of light drifting and
folding inside it like smoke or silk, rendered by a small GLSL fragment
shader in a QOpenGLWidget. All per-pixel work runs on the GPU; each frame
Python only eases a few numbers (time, flow, audio level, state weights) and
sends them to the shader as uniforms.

How the shader fakes it:
- every pixel inside the circle is a point on a sphere (x, y, z = sqrt(1-x²-y²)),
  rotated so the sphere slowly turns;
- sheets: low-frequency 3D noise sampled at that point, with "domain warping"
  (one noise layer bends where the next is sampled) so big shapes drift and
  fold slowly. A sheet is where the noise is near 0.5, with a smooth falloff,
  plus a faint fine-thread texture along it. Two noise layers per point;
- the back of the sphere is sampled too and shown dimmer, so it looks see-through;
  sheets glow brighter toward the edge and where front and back overlap;
- a glowing Fresnel rim (electric blue, pinker toward the bottom) and a soft glow.
Sound (your mic while listening, the voice while speaking) bends the sheets
more, makes them flow faster, a little thicker and brighter, and lights the rim.

If OpenGL isn't available, a simple painted orb is used instead (SimpleOrb).

Smoothness: each frame starts on a display refresh (DwmFlush), as close to 60 FPS as
divides evenly (60 Hz -> 60, 144 Hz -> 72, 165 Hz -> 55), using real elapsed
time. Nothing is drawn while the orb is hidden, minimized or the screen is locked.
"""

import array
import ctypes
import glob
import math
import random
import time

from voice_orb import config
from voice_orb.config import KIOSK, WINDOWS

if WINDOWS:
    import ctypes.wintypes

from PySide6.QtCore import QElapsedTimer, QEvent, QPoint, QPointF, QPropertyAnimation, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QFontMetrics, QIcon, QImage, QOffscreenSurface, QOpenGLContext, QPainter,
                           QPen, QPixmap, QRadialGradient, QSurfaceFormat, QVector2D, QVector4D)
from PySide6.QtOpenGL import QOpenGLBuffer, QOpenGLFramebufferObject, QOpenGLShader, QOpenGLShaderProgram
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget

SIZE = 128     # widget size in pixels: the sphere is ~86 px across, the rest is glow
RADIUS = 0.67  # sphere radius as a fraction of half the widget's height
KIOSK_RADIUS = 0.70  # kiosk: the sphere is ~70% of the screen height
KIOSK_FPS_ACTIVE, KIOSK_FPS_IDLE = 30, 20  # the Pi's SPI screen tops out around 40 fps

# OpenGL constants (PySide6 doesn't export them by name)
GL_COLOR_BUFFER_BIT, GL_FLOAT, GL_TRIANGLE_STRIP = 0x4000, 0x1406, 5

VERTEX_SHADER = """
attribute vec2 pos;
void main() { gl_Position = vec4(pos, 0.0, 1.0); }
"""

FRAGMENT_SHADER = """
uniform vec2  u_res;     // widget size in pixels
uniform float u_time;    // seconds (slow glow breathing)
uniform float u_flow;    // flow clock: drifts slowly, faster with sound (integrated in Python, so no jumps)
uniform float u_spin;    // sphere rotation, radians
uniform float u_audio;   // smoothed sound level 0..1 (mic when listening, voice when speaking)
uniform vec4  u_mode;    // state weights 0..1: x listening, y thinking, z speaking, w muted
uniform float u_red;     // error tint 0..1
uniform float u_radius;  // sphere radius as a fraction of half the widget
uniform float u_bright;  // overall brightness 0..1 (the kiosk screen dims when idle)

float hash(vec3 p) {
    p = fract(p * 0.3183099 + 0.1);
    p *= 17.0;
    return fract(p.x * p.y * p.z * (p.x + p.y + p.z));
}

// Smooth 3D value noise, 0..1
float noise(vec3 x) {
    vec3 i = floor(x);
    vec3 f = fract(x);
    f = f * f * (3.0 - 2.0 * f);
    return mix(mix(mix(hash(i), hash(i + vec3(1, 0, 0)), f.x),
                   mix(hash(i + vec3(0, 1, 0)), hash(i + vec3(1, 1, 0)), f.x), f.y),
               mix(mix(hash(i + vec3(0, 0, 1)), hash(i + vec3(1, 0, 1)), f.x),
                   mix(hash(i + vec3(0, 1, 1)), hash(i + vec3(1, 1, 1)), f.x), f.y), f.z);
}

// A soft sheet of light at sphere point p (0..1), and a fine thread texture along it.
// Low frequencies -> a few big shapes. The first noise bends where the second is
// sampled (domain warping), so the sheets drift and fold into each other.
float sheet(vec3 p, out float thread) {
    float bend = 1.2 + 1.1 * u_audio;                            // louder = twists and bends more
    float w = noise(p * 0.85 + vec3(0.0, u_flow * 0.21, u_flow * 0.15));
    vec3 q = p * vec3(1.05, 0.7, 1.05) + bend * vec3(w, 0.6 * w, -0.8 * w)
             + vec3(u_flow * 0.09, -u_flow * 0.06, 0.0);
    float n = noise(q);
    float width = 0.17 + 0.06 * u_audio;                         // a little thicker when loud
    float s = 1.0 - smoothstep(0.0, width, abs(n - 0.5));        // smooth falloff at the edges
    thread = 0.82 + 0.18 * sin(n * 110.0);                       // faint threads running along the sheet
    return s * s * 0.8;                                          // soft, translucent body
}

vec3 turn(vec3 p, float c, float s) {
    p = vec3(c * p.x + s * p.z, p.y, -s * p.x + c * p.z);              // spin around the vertical axis
    return vec3(p.x, 0.94 * p.y - 0.34 * p.z, 0.34 * p.y + 0.94 * p.z);  // tilt the axis ~20 degrees
}

void main() {
    vec2 uv = (gl_FragCoord.xy * 2.0 - u_res) / u_res.y;    // -1..1 across the widget
    vec2 s = uv / u_radius;
    float d = length(s);                                     // 1.0 = sphere edge
    float breathe = 0.5 + 0.5 * sin(u_time * 1.1);
    float listen = u_mode.x, speak = u_mode.z;

    vec3 deep     = vec3(0.01, 0.03, 0.15);
    vec3 electric = vec3(0.12, 0.45, 1.00);
    vec3 cyan     = vec3(0.30, 0.90, 1.00);
    vec3 violet   = vec3(0.58, 0.28, 1.00);
    vec3 pink     = vec3(1.00, 0.30, 0.50);

    // Listening leans cyan, speaking leans purple/pink
    vec3 tone = mix(electric, cyan, 0.65 * listen);
    tone = mix(tone, mix(violet, pink, 0.35), 0.7 * speak);
    vec3 tone2 = mix(mix(violet, cyan, 0.5 * listen), pink, 0.4 * speak);   // the far side's hue
    float bright = 0.95 + 0.12 * breathe + 0.6 * u_audio;

    vec3 col = vec3(0.0);
    float a = 0.0;
    float inside = 1.0 - smoothstep(0.98, 1.0, d);           // soft sphere edge
    if (d < 1.0) {
        float z = sqrt(1.0 - d * d);
        float c = cos(u_spin), sn = sin(u_spin);
        float tf, tb;
        float front = sheet(turn(vec3(s, z), c, sn), tf);
        float back = sheet(turn(vec3(s, -z), c, sn), tb);    // far side, seen through the glass
        float rim = pow(1.0 - z, 3.0);                        // Fresnel: 0 in the middle, 1 at the edge
        float curve = 0.5 + 1.2 * rim;                        // sheets glow brighter where they curve away

        col += tone * front * tf * curve * bright;
        col += tone2 * back * tb * 0.45 * curve * bright;
        col += mix(tone, vec3(1.0), 0.3) * front * back * 0.8 * bright;   // brightest where they overlap

        float bottom = smoothstep(0.1, 0.95, -s.y);           // pinker toward the bottom of the rim
        vec3 rimCol = mix(electric, pink, 0.55 * bottom);
        rimCol = mix(rimCol, cyan, 0.4 * listen);
        rimCol = mix(rimCol, violet, 0.35 * speak);
        col += rimCol * rim * (1.7 + 1.8 * u_audio + 0.3 * breathe);
        col += deep * 0.6 * (1.0 - rim);                      // mostly dark, see-through interior
        col *= inside;
        a = 0.45 * (1.0 - rim) * inside;                      // tints the desktop behind dark blue
    }
    // Soft outer glow; it fills in exactly where the sphere's edge fades (no seam),
    // and fades out before the widget edge.
    float glow = exp(-max(d - 1.0, 0.0) * 4.5) * (1.0 - smoothstep(0.8, 1.0, length(uv)));
    vec3 glowCol = mix(mix(electric, pink, 0.3 * smoothstep(0.2, 1.2, -s.y)), cyan, 0.35 * listen);
    glowCol = mix(glowCol, violet, 0.4 * speak);
    col += glowCol * glow * (0.38 + 0.1 * breathe + 0.45 * u_audio) * (1.0 - inside);

    // Error (red) and muted (gray) tints
    float lum = dot(col, vec3(0.3, 0.59, 0.11));
    col = mix(col, vec3(lum * 1.6, lum * 0.35, lum * 0.3), u_red * 0.85);
    col = mix(col, vec3(lum), u_mode.w * 0.85);

    col = clamp(col * u_bright, 0.0, 1.0);
#ifdef OPAQUE
    gl_FragColor = vec4(col, 1.0);  // kiosk: solid color on black
#else
    // Light is additive: opacity follows brightness, so the orb never darkens the desktop
    // except the faint glass tint. Output is premultiplied (color <= alpha).
    a = max(a, max(col.r, max(col.g, col.b)));
    gl_FragColor = vec4(min(col, vec3(a)), a);
#endif
}
"""

# One full-widget rectangle (two triangles); the fragment shader does everything else.
_QUAD = array.array("f", [-1, -1, 1, -1, -1, 1, 1, 1]).tobytes()


class _Renderer:
    """The compiled shader + rectangle. Needs a current OpenGL context."""

    def __init__(self, opaque=False):
        # Desktop OpenGL (Windows) takes GLSL 1.20; OpenGL ES (Raspberry Pi) takes GLSL ES 1.00,
        # which also needs a default float precision. The shader body works with both.
        es = QOpenGLContext.currentContext().isOpenGLES()
        header = "#version 100\nprecision highp float;\n" if es else "#version 120\n"
        if opaque:
            header += "#define OPAQUE\n"
        self.program = QOpenGLShaderProgram()
        p = self.program
        if not (p.addShaderFromSourceCode(QOpenGLShader.Vertex, header + VERTEX_SHADER)
                and p.addShaderFromSourceCode(QOpenGLShader.Fragment, header + FRAGMENT_SHADER)):
            raise RuntimeError(p.log())
        p.bindAttributeLocation("pos", 0)
        if not p.link():
            raise RuntimeError(p.log())
        self.loc = {name: p.uniformLocation(name) for name in
                    ("u_res", "u_time", "u_flow", "u_spin", "u_audio", "u_mode", "u_red", "u_radius",
                     "u_bright")}
        self.quad = QOpenGLBuffer(QOpenGLBuffer.VertexBuffer)
        self.quad.create()
        self.quad.bind()
        self.quad.allocate(_QUAD, len(_QUAD))

    def draw(self, gl, w, h, u):
        """u: the uniform values (see OrbMotion.uniforms)."""
        gl.glClearColor(0, 0, 0, 0)
        gl.glClear(GL_COLOR_BUFFER_BIT)
        p, loc = self.program, self.loc
        p.bind()
        p.setUniformValue(loc["u_res"], QVector2D(w, h))
        p.setUniformValue(loc["u_mode"], QVector4D(*u["mode"]))
        for name in ("time", "flow", "spin", "audio", "red", "radius", "bright"):
            p.setUniformValue1f(loc["u_" + name], u[name])
        self.quad.bind()
        p.enableAttributeArray(0)
        p.setAttributeBuffer(0, GL_FLOAT, 0, 2, 0)
        gl.glDrawArrays(GL_TRIANGLE_STRIP, 0, 4)


def _alpha_format():
    fmt = QSurfaceFormat()
    fmt.setAlphaBufferSize(8)  # needed for a see-through window
    return fmt


# ---------------------------------------------------------------------------
# Motion: state, easing and the frame loop (shared by both orb widgets)
# ---------------------------------------------------------------------------
STATES = ("listening", "thinking", "speaking")  # idle = none of them
WM_WTSSESSION_CHANGE, WTS_SESSION_LOCK, WTS_SESSION_UNLOCK = 0x02B1, 0x7, 0x8


class OrbMotion:
    """Mixed into the orb widgets: everything except the drawing itself."""

    def _setup(self):
        if KIOSK:  # fills the screen on black (shown with showFullScreen), no mouse cursor
            self.setWindowFlags(Qt.FramelessWindowHint)
            self.setCursor(Qt.BlankCursor)
        else:
            # Frameless + always on top + "Tool" (no taskbar button), see-through background
            self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
            self.setAttribute(Qt.WA_TranslucentBackground)
            self.setFixedSize(SIZE, SIZE)
            self.setCursor(Qt.PointingHandCursor)

        self.state = "idle"
        self.muted = False
        self.flow = self.spin = 0.0  # flow clock and rotation
        self.audio = 0.0             # smoothed sound level
        self.mode = [0.0, 0.0, 0.0]  # eased weights for listening / thinking / speaking
        self.gray = self.red = 0.0
        self._speed = 0.12           # eased flow speed
        self._level_target = self._voice = 0.0
        self._drag_start, self._dragging = None, False
        self._running = self._locked = self._session_hooked = False
        self.bright = 1.0             # eased screen brightness (kiosk dimming)
        self._dimmed = False
        self._last_active = 0.0       # when anything last happened (for dimming)

        self._clock = QElapsedTimer()
        self._clock.start()
        self._last_t = 0.0
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)  # Windows' default timer snaps to a coarse 15.6 ms tick
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._tick)

    # ---- public API (call from the GUI thread) ----
    def set_state(self, state):
        """idle / listening / thinking / speaking"""
        self.state = state
        self.wake()
        if state != "listening":
            self._level_target = 0.0

    def set_level(self, level):
        """Mic volume 0..1 while listening."""
        self._level_target = max(0.0, min(1.0, level))

    def kick(self, _=None):
        """A spoken word started (Windows voice, which reports no volume): a burst per word."""
        self._voice = max(self._voice, random.uniform(0.65, 1.0))

    def set_voice(self, level):
        """The real loudness 0..1 of the speech as it plays (Piper on the Pi)."""
        self._voice = max(self._voice, level)  # rises at once, then fades smoothly in _tick

    def set_muted(self, muted):
        self.muted = muted
        self.wake()

    def flash_error(self):
        """Brief red tint, then back to normal."""
        self.red = 1.0
        self.wake()

    def wake(self):
        """Something happened: undim the screen (kiosk) and restart the inactivity countdown."""
        self._last_active = self._now()

    def _should_dim(self):
        """Kiosk: dim when idle for a while (much sooner at night)."""
        if not KIOSK or self.state != "idle":
            return False
        limit = config.DIM_AFTER_MINUTES * 60
        try:
            start, end = (int(h) for h in config.NIGHT_HOURS.split("-"))
            hour = time.localtime().tm_hour
            if (start <= hour or hour < end) if start > end else (start <= hour < end):
                limit = 20
        except ValueError:  # NIGHT_HOURS empty or not "start-end": no night mode
            pass
        return self._now() - self._last_active > limit

    # ---- animation ----
    def _now(self):
        return self._clock.elapsed() / 1000.0

    def _resume(self):
        if self.isVisible() and not self.isMinimized() and not self._locked and not self._running:
            self._running = True
            self._last_t = self._now()
            self._tick()

    def _pause(self):
        self._running = False
        self._timer.stop()

    def _tick(self):
        if not self._running:
            return
        self._sync()
        t = self._now()
        dt = min(0.1, t - self._last_t)  # real elapsed time, so speed is the same at any frame rate
        self._last_t = t

        # Sound: your mic when listening, the voice when speaking.
        # Fast attack, slow release: swells quickly, settles gently (fluid, not twitchy).
        self._voice *= math.exp(-dt * 3)  # each word's burst fades out
        raw = {"listening": self._level_target, "speaking": self._voice}.get(self.state, 0.0)
        loud = min(1.0, raw * 1.4)
        self.audio += (loud - self.audio) * min(1.0, dt * (10 if loud > self.audio else 1.5))

        ease = min(1.0, dt * 2.5)  # state changes blend over ~1 s
        for i, name in enumerate(STATES):
            self.mode[i] += ((1.0 if self.state == name else 0.0) - self.mode[i]) * ease
        self.gray += ((1.0 if self.muted else 0.0) - self.gray) * ease
        self.red = max(0.0, self.red - dt * 1.2)  # fades over ~1 s
        dim = self._should_dim()
        if dim != self._dimmed:
            self._dimmed = dim
            _set_backlight(config.DIM_LEVEL if dim else 1.0)
        target = config.DIM_LEVEL if dim else 1.0
        self.bright += (target - self.bright) * min(1.0, dt * (1.0 if dim else 6.0))  # fade out slowly, in fast

        listen, think, speak = self.mode
        speed = 0.12 + 0.5 * think + (0.25 + 0.9 * self.audio) * (listen + speak)  # idle stays calm
        self._speed += (speed - self._speed) * min(1.0, dt * 1.5)
        self.flow += self._speed * dt
        self.spin += (0.1 + 0.45 * think) * dt  # one direction; faster while thinking

        self.update()
        if KIOSK:  # capped, to save the Pi's CPU and the SPI screen's bandwidth
            if self._dimmed and abs(self.bright - config.DIM_LEVEL) < 0.01:
                fps = 5  # dimmed: barely anything to see, so barely any work
            else:
                fps = KIOSK_FPS_IDLE if self.state == "idle" else KIOSK_FPS_ACTIVE
            self._timer.start(1000 // fps)
        else:
            self._after_tick()

    def uniforms(self):
        return dict(time=self._now(), flow=self.flow, spin=self.spin, audio=self.audio,
                    mode=(*self.mode, self.gray), red=self.red, radius=KIOSK_RADIUS if KIOSK else RADIUS,
                    bright=self.bright)

    # ---- stop rendering when nobody can see it ----
    def showEvent(self, e):
        if WINDOWS and not self._session_hooked:  # ask Windows to tell this window about lock/unlock
            ctypes.windll.wtsapi32.WTSRegisterSessionNotification(ctypes.wintypes.HWND(int(self.winId())), 0)
            self._session_hooked = True
        self._resume()

    def hideEvent(self, e):
        self._pause()

    def changeEvent(self, e):
        if e.type() == QEvent.WindowStateChange:
            self._pause() if self.isMinimized() else self._resume()
        super().changeEvent(e)

    def nativeEvent(self, event_type, message):
        if not WINDOWS:  # only Windows sends the lock/unlock messages read below
            return False, 0
        msg = ctypes.wintypes.MSG.from_address(int(message))
        if msg.message == WM_WTSSESSION_CHANGE:
            if msg.wParam == WTS_SESSION_LOCK:
                self._locked = True
                self._pause()
            elif msg.wParam == WTS_SESSION_UNLOCK:
                self._locked = False
                self._resume()
        return False, 0

    # ---- mouse: click vs drag ----
    def mousePressEvent(self, e):
        if KIOSK and self._dimmed:  # the first tap on a dimmed screen just wakes it up
            self.wake()
            return
        self.wake()
        if e.button() == Qt.LeftButton:
            self._drag_start = (e.globalPosition().toPoint(), self.pos())
            self._dragging = False
        elif e.button() == Qt.RightButton:
            self.menu_requested.emit(e.globalPosition().toPoint())

    def mouseMoveEvent(self, e):
        if KIOSK:  # fullscreen: nothing to drag
            return
        if self._drag_start and e.buttons() & Qt.LeftButton:
            start_mouse, start_pos = self._drag_start
            delta = e.globalPosition().toPoint() - start_mouse
            if delta.manhattanLength() > 4:  # moved enough to count as a drag
                self._dragging = True
            if self._dragging:
                self.move(start_pos + delta)
                self.moved.emit()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self._drag_start:
            if not self._dragging:
                self.clicked.emit()
            self._drag_start = None


def _set_backlight(fraction):
    """The Pi screen's backlight, if Linux exposes one we may write (setup.sh allows it)."""
    if WINDOWS or not KIOSK:
        return
    for device in glob.glob("/sys/class/backlight/*"):
        try:
            with open(device + "/max_brightness") as f:
                top = int(f.read())
            with open(device + "/brightness", "w") as f:
                f.write(str(round(top * fraction)))
        except (OSError, ValueError):
            pass  # no permission or not adjustable: the on-screen dimming still works


class GLOrb(OrbMotion, QOpenGLWidget):
    """The orb, drawn by the GPU shader. Frames are paced by the display's refreshes."""

    clicked = Signal()               # left click (not a drag)
    moved = Signal()                 # dragged to a new position
    menu_requested = Signal(QPoint)  # right click (global position)

    def __init__(self):
        super().__init__()
        self.setFormat(_alpha_format())
        self._setup()
        self._renderer = None

    def _sync(self):
        # Wait (sleeping, not spinning) for the desktop compositor's next refresh, so every
        # frame starts on a refresh. Measured: for a see-through window the GPU swap itself
        # doesn't wait for the display, so frames drifted between refreshes.
        if WINDOWS and not KIOSK:  # kiosk uses a fixed frame-rate cap instead
            ctypes.windll.dwmapi.DwmFlush()

    def _after_tick(self):
        hz = self.screen().refreshRate() or 60
        refresh_ms = 1000 / hz
        every = max(1, round(hz / 60))  # a new frame every N refreshes, as close to 60 FPS as fits evenly
        # wake half a refresh before the target refresh; _sync() then waits for it exactly
        self._timer.start(max(0, round(every * refresh_ms - refresh_ms / 2)))

    def initializeGL(self):
        self._renderer = _Renderer(opaque=KIOSK)

    def paintGL(self):
        dpr = self.devicePixelRatioF()
        self._renderer.draw(self.context().functions(), self.width() * dpr, self.height() * dpr, self.uniforms())


class SimpleOrb(OrbMotion, QWidget):
    """Fallback when OpenGL isn't available: a plain painted glowing orb."""

    clicked = Signal()
    moved = Signal()
    menu_requested = Signal(QPoint)

    def __init__(self):
        super().__init__()
        self._setup()

    def _sync(self):
        pass

    def _after_tick(self):
        self._timer.start(16)  # ~60 FPS

    def paintEvent(self, event):
        p = QPainter(self)
        if KIOSK:
            p.fillRect(self.rect(), Qt.black)
        _paint_simple(p, self.width(), self.uniforms(), self.height())
        p.end()


def _paint_simple(p, size, u, height=None):
    """The fallback orb: a glow, a dark blue sphere and a bright rim, tinted like the shader."""
    def tint(r, g, b, a=255):
        lum = 0.3 * r + 0.59 * g + 0.11 * b
        red = u["red"] * 0.85
        r, g, b = r + (min(255, lum * 1.6) - r) * red, g + (lum * 0.35 - g) * red, b + (lum * 0.3 - b) * red
        gray = u["mode"][3] * 0.85
        return QColor(int(r + (lum - r) * gray), int(g + (lum - g) * gray), int(b + (lum - b) * gray),
                      max(0, min(255, int(a))))

    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setOpacity(u.get("bright", 1.0))
    height = height or size
    c = QPointF(size / 2, height / 2)
    size = min(size, height)  # kiosk screens aren't square: fit the shorter side
    R = size / 2 * u["radius"]
    glow = QRadialGradient(c, size / 2)
    glow.setColorAt(R / (size / 2), tint(40, 110, 255, 110 + 100 * u["audio"]))
    glow.setColorAt(1.0, tint(40, 110, 255, 0))
    p.setBrush(glow)
    p.drawEllipse(c, size / 2, size / 2)
    body = QRadialGradient(c, R)
    body.setColorAt(0.0, tint(5, 12, 50, 130))
    body.setColorAt(0.75, tint(25, 90, 255, 190))
    body.setColorAt(1.0, tint(110, 220, 255, 255))
    p.setBrush(body)
    p.drawEllipse(c, R, R)


# ---------------------------------------------------------------------------
# Choosing the orb, icons and still frames
# ---------------------------------------------------------------------------
_gl_works = None  # found out the first time we render offscreen


def render_orb_image(size, **look):
    """
    A still frame as a QImage (for icons). Rendered on the GPU without a window;
    falls back to the painted orb if OpenGL isn't available.
    look: optional overrides, e.g. mode=(1, 0, 0, 0), audio=0.8, red=1.
    """
    global _gl_works
    u = dict(time=0.8, flow=3.0, spin=0.6, audio=0.0, mode=(0.0, 0.0, 0.0, 0.0), red=0.0, radius=0.8,
             bright=1.0)
    u.update(look)
    side = max(size, 128)  # render big enough for detail, then scale down smoothly
    try:
        if QApplication.instance() is None:  # an OpenGL context without one crashes natively
            raise RuntimeError("needs a running QApplication")
        ctx = QOpenGLContext()
        ctx.setFormat(_alpha_format())
        surface = QOffscreenSurface()
        surface.setFormat(ctx.format())
        surface.create()
        if not (ctx.create() and ctx.makeCurrent(surface)):
            raise RuntimeError("no OpenGL context")
        fbo = QOpenGLFramebufferObject(QSize(side, side))
        fbo.bind()
        gl = ctx.functions()
        gl.glViewport(0, 0, side, side)
        _Renderer().draw(gl, side, side, u)
        img = fbo.toImage()
        fbo.release()
        ctx.doneCurrent()
        _gl_works = True
    except Exception as e:
        print(f"OpenGL not available ({e}); using the simple orb.")
        _gl_works = False
        img = QImage(side, side, QImage.Format_ARGB32_Premultiplied)
        img.fill(Qt.transparent)
        p = QPainter(img)
        _paint_simple(p, side, u)
        p.end()
    return img if side == size else img.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)


def orb_icon():
    """A QIcon with the orb at several sizes (for the tray)."""
    big = render_orb_image(128)
    icon = QIcon()
    for s in (16, 20, 24, 32, 48, 64):
        icon.addPixmap(QPixmap.fromImage(big.scaled(s, s, Qt.KeepAspectRatio, Qt.SmoothTransformation)))
    return icon


def create_orb():
    """The GPU orb if OpenGL works here, otherwise the simple painted one (so the app never crashes)."""
    if _gl_works is None:
        render_orb_image(16)  # finds out whether OpenGL works
    return GLOrb() if _gl_works else SimpleOrb()


class SpeechBubble(QWidget):
    """A small rounded bubble that shows what you said and the reply, then fades."""

    MAX_TEXT_WIDTH = 260

    def __init__(self, parent=None):
        """parent: in kiosk mode, the fullscreen orb (the bubble is drawn inside it, along the bottom)."""
        super().__init__(parent)
        self.setAttribute(Qt.WA_TranslucentBackground)
        if parent is None:
            self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                                | Qt.WindowDoesNotAcceptFocus)
            self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.hide()

        self.you_label = QLabel()
        self.you_label.setStyleSheet("color: #A8D8FF; font-size: 9pt; font-style: italic;")
        self.reply_label = QLabel()
        self.reply_label.setStyleSheet("color: #EEF6FF; font-size: 10pt;")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(4)
        for label in (self.you_label, self.reply_label):
            label.setWordWrap(True)
            layout.addWidget(label)

        self._anchor = None
        self._hold = QTimer(self, singleShot=True)
        self._hold.timeout.connect(self.fade_out)
        self._fade = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade.setDuration(700)
        self._fade.finished.connect(self._fade_done)

    def show_message(self, you=None, reply=None):
        """Show text and keep it up until fade_later() is called."""
        for label, text in ((self.you_label, f"You: {you}" if you else ""),
                            (self.reply_label, reply or "")):
            label.setText(text)
            label.setVisible(bool(text))
            if text:  # give word-wrapped labels a definite width
                natural = QFontMetrics(label.font()).horizontalAdvance(text) + 4
                label.setFixedWidth(min(self._text_width(), natural))
        self._hold.stop()
        self._fade.stop()
        self.setWindowOpacity(1.0)
        self.adjustSize()
        self.reposition()
        self.show()
        self.raise_()

    def fade_later(self, ms=None):
        """Start the countdown to fade out (longer text stays longer)."""
        if not self.isVisible():
            return
        if ms is None:
            chars = len(self.you_label.text()) + len(self.reply_label.text())
            ms = min(12000, 3500 + 45 * chars)
        self._hold.start(ms)

    def _text_width(self):
        if self.parent() is not None:  # kiosk: as wide as the screen allows
            return self.parent().width() - 2 * 8 - 28  # screen margins + bubble padding
        return self.MAX_TEXT_WIDTH

    def fade_out(self):
        if self.parent() is not None:  # a child widget has no window opacity to fade
            self.hide()
            return
        self._fade.stop()
        self._fade.setStartValue(self.windowOpacity())
        self._fade.setEndValue(0.0)
        self._fade.start()

    def _fade_done(self):
        if self.windowOpacity() < 0.01:
            self.hide()

    def attach_to(self, widget):
        self._anchor = widget

    def reposition(self):
        """Sit to the left of the orb (or right, if there's no room); kiosk: along the bottom."""
        if not self._anchor:
            return
        if self.parent() is not None:
            margin = 8
            self.move(margin, self.parent().height() - self.height() - margin)
            return
        g = self._anchor.geometry()
        screen = self._anchor.screen().availableGeometry()
        gap = int(self._anchor.width() * 0.38)  # just past the sphere's edge
        x = g.center().x() - gap - self.width()
        if x < screen.left():
            x = g.center().x() + gap
        y = g.center().y() - self.height() // 2
        y = max(screen.top(), min(y, screen.bottom() - self.height()))
        self.move(x, y)

    def mousePressEvent(self, e):
        self.fade_out()  # click to dismiss

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(90, 170, 255, 150), 1.2))
        p.setBrush(QColor(14, 22, 44, 236))
        p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 14, 14)
        p.end()


def place_bottom_right(widget, margin=8):
    screen = QApplication.primaryScreen().availableGeometry()
    widget.move(screen.right() - widget.width() - margin,
                screen.bottom() - widget.height() - margin)
