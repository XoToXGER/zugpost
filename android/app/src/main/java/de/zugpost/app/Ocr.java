package de.zugpost.app;

import ai.onnxruntime.OnnxTensor;
import ai.onnxruntime.OrtEnvironment;
import ai.onnxruntime.OrtException;
import ai.onnxruntime.OrtSession;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.FloatBuffer;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.List;

/** Texterkennung mit den Modellen PP-OCRv6 von PaddleOCR (Apache 2.0), rechnet vollständig auf dem Gerät. Erst Zeilen finden, dann jede Zeile lesen. */
final class Ocr implements AutoCloseable {
    /** Eine Zeile: Mitte, Breite, Höhe und Neigung im Bild */
    static final class Line { String text = ""; double score, x, y, w, h, a; }

    private static final float THRESH = .3f, BOX = .5f; private static final double GROW = 1.6; private static final int H = 48, MINW = 320, MAXW = 3200;
    private final OrtEnvironment env = OrtEnvironment.getEnvironment(); private final OrtSession det, rec; private final String[] chars; private final float[] ok;

    /** list: die Zeichen des Lesemodells, eines je Zeile (aus dem Modell selbst liest Java sie nicht vollständig) */
    Ocr(ByteBuffer d, ByteBuffer r, String list) throws OrtException {
        try (OrtSession.SessionOptions o = new OrtSession.SessionOptions()) {
            o.setIntraOpNumThreads(Math.max(1, Math.min(4, Runtime.getRuntime().availableProcessors() - 1))); o.setMemoryPatternOptimization(false); o.setCPUArenaAllocator(false); det = env.createSession(d, o); rec = env.createSession(r, o);
        }
        String[] c = list.split("\n", -1); chars = new String[c.length + 2]; chars[0] = ""; System.arraycopy(c, 0, chars, 1, c.length); chars[c.length + 1] = " "; ok = new float[chars.length]; for (int i = 0; i < ok.length; i++) ok[i] = i == 0 ? 1 : !latin(chars[i]) ? 0 : foreign(chars[i]) ? .4f : 1;
    }

    @Override public void close() throws OrtException { det.close(); rec.close(); }

    /** Das Modell kennt auch Chinesisch und Japanisch; in Briefen hier wären solche Zeichen immer falsch gelesen */
    private static boolean latin(String s) { for (int i = 0; i < s.length(); i++) { char c = s.charAt(i); if (!(c < 0x250 || c >= 0x2010 && c < 0x2070 || c >= 0x20A0 && c < 0x2150 || c == 0x2212 || c == 0x2022 || c >= 0x25A0 && c < 0x2720)) return false; } return true; }

    /** Buchstaben mit fremden Akzenten nur bei deutlichem Vorsprung, sonst wird aus einem Staubkorn schnell ein „è“ */
    private static boolean foreign(String s) { for (int i = 0; i < s.length(); i++) if (s.charAt(i) >= 0xC0 && s.charAt(i) < 0x250 && "ÄÖÜäöüß".indexOf(s.charAt(i)) < 0) return true; return false; }

    List<Line> read(int[] px, int w, int h) throws OrtException {
        List<Line> l = find(px, w, h), out = new ArrayList<>(); for (Line x : l) { text(px, w, h, x); if (x.score >= .6 && !x.text.isEmpty()) out.add(x); }
        return straight(out);
    }

    // Zeilen finden
    private List<Line> find(int[] px, int w, int h) throws OrtException {
        double k = Math.min(1984. / Math.max(w, h), Math.max(1, Math.min(2, 736. / Math.min(w, h)))); int W = Math.max(32, (int) Math.round(w * k / 32) * 32), Q = Math.max(32, (int) Math.round(h * k / 32) * 32); FloatBuffer b = floats(3 * W * Q); double sx = (double) w / W, sy = (double) h / Q; float[] c = new float[3];
        for (int y = 0; y < Q; y++) for (int x = 0; x < W; x++) { sample(px, w, h, (x + .5) * sx - .5, (y + .5) * sy - .5, c); int i = y * W + x; for (int n = 0; n < 3; n++) b.put(n * W * Q + i, c[2 - n] / 127.5f - 1); }
        float[] p = new float[W * Q]; try (OnnxTensor t = OnnxTensor.createTensor(env, b, new long[]{1, 3, Q, W}); OrtSession.Result r = det.run(Collections.singletonMap("x", t))) { ((OnnxTensor) r.get(0)).getFloatBuffer().get(p); }
        boolean[] m = new boolean[W * Q]; for (int y = 0; y < Q; y++) for (int x = 0; x < W; x++) if (p[y * W + x] > THRESH) { m[y * W + x] = true; if (x + 1 < W) m[y * W + x + 1] = true; if (y + 1 < Q) { m[(y + 1) * W + x] = true; if (x + 1 < W) m[(y + 1) * W + x + 1] = true; } }
        List<Line> out = new ArrayList<>(); int[] stack = new int[W * Q];
        for (int s = 0; s < m.length; s++) {
            if (!m[s]) continue;
            int n = 0; stack[n++] = s; m[s] = false; int top = Q, bot = 0; int[] lo = new int[Q], hi = new int[Q]; Arrays.fill(lo, Integer.MAX_VALUE); Arrays.fill(hi, -1);
            while (n > 0) { int i = stack[--n], x = i % W, y = i / W; top = Math.min(top, y); bot = Math.max(bot, y); lo[y] = Math.min(lo[y], x); hi[y] = Math.max(hi[y], x);
                for (int dy = -1; dy <= 1; dy++) for (int dx = -1; dx <= 1; dx++) { int X = x + dx, Y = y + dy; if (X >= 0 && Y >= 0 && X < W && Y < Q && m[Y * W + X]) { m[Y * W + X] = false; stack[n++] = Y * W + X; } } }
            List<double[]> pt = new ArrayList<>(); for (int y = top; y <= bot; y++) if (hi[y] >= 0) { pt.add(new double[]{lo[y], y}); if (hi[y] > lo[y]) pt.add(new double[]{hi[y], y}); }
            Line l = rect(hull(pt)); if (Math.min(l.w, l.h) < 3 || mean(p, W, Q, l) < BOX) continue;
            double d = l.w * l.h * GROW / (2 * (l.w + l.h)); l.w += 2 * d; l.h += 2 * d; if (l.h > 1.5 * l.w) continue;  // senkrechte Striche und Falzmarken
            double ex = Math.cos(l.a) * sx, ey = Math.sin(l.a) * sy, u = Math.hypot(ex, ey), v = Math.hypot(Math.sin(l.a) * sx, Math.cos(l.a) * sy); l.x = (l.x + .5) * sx - .5; l.y = (l.y + .5) * sy - .5; l.a = Math.atan2(ey, ex); l.w *= u; l.h *= v; if (l.w > 3 && l.h > 3) out.add(l);
        }
        return out;
    }

    private static List<double[]> hull(List<double[]> p) {
        p.sort((a, b) -> a[0] != b[0] ? Double.compare(a[0], b[0]) : Double.compare(a[1], b[1])); if (p.size() < 3) return p;
        double[][] q = new double[2 * p.size()][]; int k = 0;
        for (int i = 0; i < p.size(); i++) { while (k > 1 && cross(q[k - 2], q[k - 1], p.get(i)) <= 0) k--; q[k++] = p.get(i); }
        for (int i = p.size() - 2, t = k + 1; i >= 0; i--) { while (k >= t && cross(q[k - 2], q[k - 1], p.get(i)) <= 0) k--; q[k++] = p.get(i); }
        return new ArrayList<>(Arrays.asList(q).subList(0, k - 1));
    }

    private static double cross(double[] o, double[] a, double[] b) { return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]); }

    /** Kleinstes Rechteck um die Punkte, Neigung zwischen -45 und 45 Grad */
    private static Line rect(List<double[]> p) {
        Line best = new Line(); double area = Double.MAX_VALUE;
        for (int i = 0; i < p.size(); i++) {
            double[] a = p.get(i), b = p.get((i + 1) % p.size()); double t = Math.atan2(b[1] - a[1], b[0] - a[0]); while (t > Math.PI / 4) t -= Math.PI / 2; while (t < -Math.PI / 4) t += Math.PI / 2;
            double c = Math.cos(t), s = Math.sin(t), l = 1e9, r = -1e9, o = 1e9, u = -1e9; for (double[] z : p) { double x = z[0] * c + z[1] * s, y = z[1] * c - z[0] * s; l = Math.min(l, x); r = Math.max(r, x); o = Math.min(o, y); u = Math.max(u, y); }
            double f = (r - l) * (u - o); if (f < area) { area = f; double x = (l + r) / 2, y = (o + u) / 2; best.x = x * c - y * s; best.y = x * s + y * c; best.w = r - l; best.h = u - o; best.a = t; }
        }
        return best;
    }

    private static double mean(float[] p, int W, int H, Line l) {
        double c = Math.cos(l.a), s = Math.sin(l.a), sum = 0; int n = 0, e = (int) Math.ceil(Math.hypot(l.w, l.h) / 2); int y0 = Math.max(0, (int) (l.y - Math.abs(s) * l.w / 2 - l.h / 2 - 1)), y1 = Math.min(H - 1, (int) (l.y + Math.abs(s) * l.w / 2 + l.h / 2 + 1)), x0 = Math.max(0, (int) (l.x - e)), x1 = Math.min(W - 1, (int) (l.x + e));
        for (int y = y0; y <= y1; y++) for (int x = x0; x <= x1; x++) { double u = (x - l.x) * c + (y - l.y) * s, v = (y - l.y) * c - (x - l.x) * s; if (Math.abs(u) <= l.w / 2 + .5 && Math.abs(v) <= l.h / 2 + .5) { sum += p[y * W + x]; n++; } }
        return n == 0 ? 0 : sum / n;
    }

    // Eine Zeile lesen
    private void text(int[] px, int w, int h, Line l) throws OrtException {
        int n = Math.min(MAXW, Math.max(8, (int) Math.ceil(H * l.w / l.h))), W = Math.max(MINW, n); FloatBuffer b = floats(3 * H * W); double c = Math.cos(l.a), s = Math.sin(l.a), du = l.w / n, dv = l.h / H; int k = Math.max(1, (int) Math.round(Math.max(du, dv))); float[] q = new float[3];
        for (int y = 0; y < H; y++) for (int x = 0; x < n; x++) {
            float r = 0, g = 0, o = 0; for (int j = 0; j < k; j++) for (int i = 0; i < k; i++) { double u = (x + (i + .5) / k) * du - l.w / 2, v = (y + (j + .5) / k) * dv - l.h / 2; sample(px, w, h, l.x + u * c - v * s, l.y + u * s + v * c, q); r += q[0]; g += q[1]; o += q[2]; }
            float f = k * k * 127.5f; int i = y * W + x; b.put(i, o / f - 1); b.put(H * W + i, g / f - 1); b.put(2 * H * W + i, r / f - 1);
        }
        try (OnnxTensor t = OnnxTensor.createTensor(env, b, new long[]{1, 3, H, W}); OrtSession.Result z = rec.run(Collections.singletonMap("x", t))) {
            OnnxTensor o = (OnnxTensor) z.get(0); long[] d = o.getInfo().getShape(); int T = (int) d[1], C = (int) d[2]; if (C != chars.length) throw new OrtException("Zeichenliste passt nicht zum Modell"); FloatBuffer f = o.getFloatBuffer(); float[] row = new float[C]; StringBuilder r = new StringBuilder(); double sum = 0; int cnt = 0, last = 0;
            for (int i = 0; i < T; i++) { f.position(i * C); f.get(row); int m = 0; for (int j = 1; j < C && j < ok.length; j++) if (row[j] * ok[j] > row[m] * ok[m]) m = j; if (m != 0 && m != last) { r.append(chars[m]); sum += row[m]; cnt++; } last = m; }
            l.text = r.toString().trim(); l.score = cnt == 0 ? 0 : sum / cnt;
        }
    }

    /** Schief liegende Seite für die Reihenfolge gerade drehen */
    private static List<Line> straight(List<Line> l) {
        double[] a = l.stream().filter(x -> x.w > 6 * x.h).mapToDouble(x -> x.a).sorted().toArray(); if (a.length == 0) return l;
        double t = a[a.length / 2], c = Math.cos(t), s = Math.sin(t); for (Line x : l) { double u = x.x * c + x.y * s, v = x.y * c - x.x * s; x.x = u; x.y = v; } return l;
    }

    private static FloatBuffer floats(int n) { return ByteBuffer.allocateDirect(4 * n).order(ByteOrder.nativeOrder()).asFloatBuffer(); }

    /** Farbe zwischen vier Bildpunkten: rot, grün, blau */
    private static void sample(int[] p, int w, int h, double x, double y, float[] o) {
        x = Math.max(0, Math.min(w - 1, x)); y = Math.max(0, Math.min(h - 1, y)); int X = Math.min(w - 2, (int) x), Y = Math.min(h - 2, (int) y); if (X < 0) X = 0; if (Y < 0) Y = 0; float fx = (float) (x - X), fy = (float) (y - Y); int X1 = Math.min(w - 1, X + 1), Y1 = Math.min(h - 1, Y + 1);
        int a = p[Y * w + X], b = p[Y * w + X1], c = p[Y1 * w + X], d = p[Y1 * w + X1]; float ka = (1 - fx) * (1 - fy), kb = fx * (1 - fy), kc = (1 - fx) * fy, kd = fx * fy;
        o[0] = (a >> 16 & 255) * ka + (b >> 16 & 255) * kb + (c >> 16 & 255) * kc + (d >> 16 & 255) * kd; o[1] = (a >> 8 & 255) * ka + (b >> 8 & 255) * kb + (c >> 8 & 255) * kc + (d >> 8 & 255) * kd; o[2] = (a & 255) * ka + (b & 255) * kb + (c & 255) * kc + (d & 255) * kd;
    }
}
