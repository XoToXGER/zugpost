package de.zugpost.app;

import android.app.Activity;
import android.content.Intent;
import android.content.IntentSender;
import android.graphics.Rect;
import android.net.Uri;
import com.google.android.gms.tasks.Tasks;
import com.google.mlkit.vision.common.InputImage;
import com.google.mlkit.vision.documentscanner.GmsDocumentScannerOptions;
import com.google.mlkit.vision.documentscanner.GmsDocumentScanning;
import com.google.mlkit.vision.documentscanner.GmsDocumentScanningResult;
import com.google.mlkit.vision.text.Text;
import com.google.mlkit.vision.text.TextRecognition;
import com.google.mlkit.vision.text.TextRecognizer;
import com.google.mlkit.vision.text.latin.TextRecognizerOptions;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.concurrent.TimeUnit;
import java.util.function.Consumer;
import org.json.JSONArray;
import org.json.JSONObject;

/** Briefe scannen: Aufnahme mit dem Scanner der Play-Dienste, Text mit ML Kit. Beides rechnet auf dem Gerät. */
final class Scan {
    private Scan() {}

    static void start(Activity a, int pages, Consumer<IntentSender> ok, Consumer<String> bad) {
        GmsDocumentScannerOptions o = new GmsDocumentScannerOptions.Builder().setGalleryImportAllowed(true).setPageLimit(pages).setResultFormats(GmsDocumentScannerOptions.RESULT_FORMAT_JPEG, GmsDocumentScannerOptions.RESULT_FORMAT_PDF).setScannerMode(GmsDocumentScannerOptions.SCANNER_MODE_FULL).build();
        GmsDocumentScanning.getClient(o).getStartScanIntent(a).addOnSuccessListener(ok::accept).addOnFailureListener(e -> bad.accept("Der Scanner steht auf diesem Gerät nicht bereit. Er gehört zu den Google-Play-Diensten und wird beim ersten Mal geladen, dafür brauchst du Internet."));
    }

    /** PDF in den eigenen Zwischenspeicher legen und den Text aller Seiten lesen */
    static JSONObject read(Activity a, Intent d, File dir) throws Exception {
        GmsDocumentScanningResult r = GmsDocumentScanningResult.fromActivityResultIntent(d); if (r == null || r.getPdf() == null) throw new IOException("leer");
        File pdf = new File(dir, "Scan.pdf"); dir.mkdirs(); try (InputStream i = open(a, r.getPdf().getUri()); OutputStream o = new FileOutputStream(pdf)) { MainActivity.copy(i, o); }
        JSONArray t = new JSONArray(); int n = 0; TextRecognizer x = TextRecognition.getClient(TextRecognizerOptions.DEFAULT_OPTIONS);
        try { if (r.getPages() != null) for (GmsDocumentScanningResult.Page p : r.getPages()) { n++; Text s = Tasks.await(x.process(InputImage.fromFilePath(a, p.getImageUri())), 60, TimeUnit.SECONDS); t.put(lines(s)); } } finally { x.close(); }
        return new JSONObject().put("path", pdf.getPath()).put("lines", t).put("pages", n).put("size", pdf.length());
    }

    private static InputStream open(Activity a, Uri u) throws IOException { InputStream i = a.getContentResolver().openInputStream(u); if (i == null) throw new IOException("leer"); return i; }

    /** Zeilen einer Seite mit ihrer Lage: [Text, links, oben, rechts, unten]. Die Reihenfolge ordnet layout.py. */
    static JSONArray lines(Text s) {
        JSONArray o = new JSONArray(); for (Text.TextBlock b : s.getTextBlocks()) for (Text.Line x : b.getLines()) { Rect r = x.getBoundingBox(); if (r != null) o.put(new JSONArray().put(x.getText()).put(r.left).put(r.top).put(r.right).put(r.bottom)); }
        return o;
    }
}
