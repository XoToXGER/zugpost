package de.zugpost.app;

import android.content.Context;
import android.content.SharedPreferences;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import java.util.Arrays;
import javax.crypto.*;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.SecretKeySpec;

/** Passwörter: verschlüsselt mit einem Schlüssel, der den Android-Schlüsselspeicher nie verlässt. */
public final class Secrets {
    private static final String NAME = "zugpost";
    private static SharedPreferences prefs() { return Core.app.getSharedPreferences("geheim", Context.MODE_PRIVATE); }

    private static synchronized SecretKey key() throws Exception {
        KeyStore ks = KeyStore.getInstance("AndroidKeyStore"); ks.load(null); SecretKey k = (SecretKey) ks.getKey(NAME, null); if (k != null) return k;
        KeyGenerator g = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore");
        g.init(new KeyGenParameterSpec.Builder(NAME, KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT).setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).setKeySize(256).build()); return g.generateKey();
    }

    public static void set(String name, String value) throws Exception {
        Cipher c = Cipher.getInstance("AES/GCM/NoPadding"); c.init(Cipher.ENCRYPT_MODE, key()); c.updateAAD(name.getBytes(StandardCharsets.UTF_8)); byte[] x = c.doFinal(value.getBytes(StandardCharsets.UTF_8)), iv = c.getIV(), o = Arrays.copyOf(iv, iv.length + x.length); System.arraycopy(x, 0, o, iv.length, x.length);
        if (!prefs().edit().putString(name, Base64.encodeToString(o, Base64.NO_WRAP)).commit()) throw new IllegalStateException("nicht gespeichert");
    }

    public static String get(String name) throws Exception {
        String s = prefs().getString(name, null); if (s == null) return null; byte[] o = Base64.decode(s, Base64.NO_WRAP); Cipher c = Cipher.getInstance("AES/GCM/NoPadding"); c.init(Cipher.DECRYPT_MODE, key(), new GCMParameterSpec(128, o, 0, 12)); c.updateAAD(name.getBytes(StandardCharsets.UTF_8)); return new String(c.doFinal(o, 12, o.length - 12), StandardCharsets.UTF_8);
    }

    public static void remove(String name) { prefs().edit().remove(name).commit(); }

    /** AES-256-GCM für Sicherungen; null bei falschem Schlüssel oder veränderten Daten */
    public static byte[] gcm(boolean encrypt, byte[] key, byte[] nonce, byte[] data, byte[] aad) throws Exception {
        Cipher c = Cipher.getInstance("AES/GCM/NoPadding"); c.init(encrypt ? Cipher.ENCRYPT_MODE : Cipher.DECRYPT_MODE, new SecretKeySpec(key, "AES"), new GCMParameterSpec(128, nonce)); c.updateAAD(aad);
        try { return c.doFinal(data); } catch (AEADBadTagException e) { return null; }
    }
}
