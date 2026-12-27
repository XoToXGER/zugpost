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
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.TimeUnit;
import java.util.function.Consumer;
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
        StringBuilder t = new StringBuilder(); int n = 0; TextRecognizer x = TextRecognition.getClient(TextRecognizerOptions.DEFAULT_OPTIONS);
        try { if (r.getPages() != null) for (GmsDocumentScanningResult.Page p : r.getPages()) { n++; Text s = Tasks.await(x.process(InputImage.fromFilePath(a, p.getImageUri())), 60, TimeUnit.SECONDS); if (t.length() > 0) t.append("\n\n"); t.append(lines(s)); } } finally { x.close(); }
        return new JSONObject().put("path", pdf.getPath()).put("text", t.toString()).put("pages", n).put("size", pdf.length());
    }

    private static InputStream open(Activity a, Uri u) throws IOException { InputStream i = a.getContentResolver().openInputStream(u); if (i == null) throw new IOException("leer"); return i; }

    /** Zeilen von oben nach unten; was auf gleicher Höhe steht, kommt in eine Zeile */
    static String lines(Text s) {
        List<Text.Line> l = new ArrayList<>(); for (Text.TextBlock b : s.getTextBlocks()) for (Text.Line x : b.getLines()) if (x.getBoundingBox() != null) l.add(x);
        l.sort((p, q) -> Integer.compare(p.getBoundingBox().centerY(), q.getBoundingBox().centerY())); StringBuilder o = new StringBuilder(); List<Text.Line> row = new ArrayList<>(); Rect f = null;
        for (Text.Line x : l) { Rect b = x.getBoundingBox(); if (f != null && Math.abs(b.centerY() - f.centerY()) > Math.max(6, f.height() / 2)) { flush(o, row); f = null; } if (f == null) f = b; row.add(x); }
        flush(o, row); return o.toString().trim();
    }

    private static void flush(StringBuilder o, List<Text.Line> row) { row.sort((p, q) -> Integer.compare(p.getBoundingBox().left, q.getBoundingBox().left)); for (int i = 0; i < row.size(); i++) o.append(i > 0 ? "   " : "").append(row.get(i).getText()); if (!row.isEmpty()) o.append("\n"); row.clear(); }
}
