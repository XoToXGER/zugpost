package de.zugpost.app;

import android.app.Activity;
import android.content.Intent;
import android.content.IntentSender;
import android.content.Context;
import android.content.res.AssetFileDescriptor;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.net.Uri;
import android.util.Log;
import com.google.mlkit.vision.documentscanner.GmsDocumentScannerOptions;
import com.google.mlkit.vision.documentscanner.GmsDocumentScanning;
import com.google.mlkit.vision.documentscanner.GmsDocumentScanningResult;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.function.Consumer;
import org.json.JSONArray;
import org.json.JSONObject;

/** Briefe scannen: Aufnahme mit dem Scanner der Play-Dienste, Text mit PaddleOCR (Ocr.java). Beides rechnet auf dem Gerät. */
final class Scan {
    private Scan() {}

    static void start(Activity a, int pages, Consumer<IntentSender> ok, Consumer<String> bad) {
        GmsDocumentScannerOptions o = new GmsDocumentScannerOptions.Builder().setGalleryImportAllowed(true).setPageLimit(pages).setResultFormats(GmsDocumentScannerOptions.RESULT_FORMAT_JPEG, GmsDocumentScannerOptions.RESULT_FORMAT_PDF).setScannerMode(GmsDocumentScannerOptions.SCANNER_MODE_FULL).build();
        GmsDocumentScanning.getClient(o).getStartScanIntent(a).addOnSuccessListener(ok::accept).addOnFailureListener(e -> bad.accept("Der Scanner steht auf diesem Gerät nicht bereit. Er gehört zu den Google-Play-Diensten und wird beim ersten Mal geladen, dafür brauchst du Internet."));
    }

    /** PDF in den eigenen Zwischenspeicher legen und den Text aller Seiten lesen */
    static JSONObject read(Activity a, Intent d, File dir, Consumer<String> page) throws Exception {
        GmsDocumentScanningResult r = GmsDocumentScanningResult.fromActivityResultIntent(d); if (r == null || r.getPdf() == null) throw new IOException("leer");
        File pdf = new File(dir, "Scan.pdf"); dir.mkdirs(); try (InputStream i = open(a, r.getPdf().getUri()); OutputStream o = new FileOutputStream(pdf)) { MainActivity.copy(i, o); }
        JSONArray t = new JSONArray(); List<GmsDocumentScanningResult.Page> ps = r.getPages(); int n = ps == null ? 0 : ps.size();
        if (n > 0) try (Ocr x = ocr(a)) {
            for (int i = 0; i < n; i++) { page.accept((i + 1) + " von " + n); try (InputStream in = open(a, ps.get(i).getImageUri())) { t.put(lines(x, BitmapFactory.decodeStream(in))); } }
        } catch (Throwable e) { Log.w(Core.TAG, "Texterkennung", e); }  // ohne Text lässt sich der Brief trotzdem ablegen
        return new JSONObject().put("path", pdf.getPath()).put("lines", t).put("pages", n).put("size", pdf.length());
    }

    static Ocr ocr(Context c) throws Exception {
        try (InputStream i = c.getAssets().open("ocr/zeichen.txt")) { java.io.ByteArrayOutputStream o = new java.io.ByteArrayOutputStream(); MainActivity.copy(i, o); return new Ocr(map(c, "ocr/zeilen.onnx"), map(c, "ocr/lesen.onnx"), new String(o.toByteArray(), StandardCharsets.UTF_8)); }
    }

    /** Modell direkt aus der App lesen, ohne Kopie im Speicher; dafür liegt es dort unkomprimiert */
    private static ByteBuffer map(Context c, String f) throws IOException { try (AssetFileDescriptor d = c.getAssets().openFd(f); FileInputStream i = d.createInputStream()) { return i.getChannel().map(FileChannel.MapMode.READ_ONLY, d.getStartOffset(), d.getLength()); } }

    private static InputStream open(Activity a, Uri u) throws IOException { InputStream i = a.getContentResolver().openInputStream(u); if (i == null) throw new IOException("leer"); return i; }

    /** Zeilen einer Seite mit ihrer Lage: [Text, links, oben, rechts, unten]. Die Reihenfolge ordnet layout.py. */
    static JSONArray lines(Ocr x, Bitmap b) throws Exception {
        JSONArray o = new JSONArray(); if (b == null) return o; int w = b.getWidth(), h = b.getHeight(); int[] p = new int[w * h]; b.getPixels(p, 0, w, 0, 0, w, h); b.recycle();
        for (Ocr.Line l : x.read(p, w, h)) o.put(new JSONArray().put(l.text).put(l.x - l.w / 2).put(l.y - l.h / 2).put(l.x + l.w / 2).put(l.y + l.h / 2)); return o;
    }
}
