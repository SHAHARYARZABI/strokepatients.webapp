package com.strokepatients.caregiver;

import android.content.Intent;
import android.net.Uri;
import android.os.Environment;
import android.util.Log;

import androidx.core.content.FileProvider;

import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.File;
import java.security.MessageDigest;
import java.util.Locale;

/**
 * Downloads the release APK from the app server and hands it to Android's
 * install flow. Nothing is installed silently: the system package installer
 * shows the normal confirmation screen, and the "unknown apps" permission is
 * asked for only when the user actually starts an install.
 */
@CapacitorPlugin(name = "DownloadAndInstall")
public class ApkUpdatePlugin extends Plugin {

    private static final String TAG = "ApkUpdate";
    private File pendingFile;

    @PluginMethod
    public void download(PluginCall call) {
        String url = call.getString("url");
        String sha256 = call.getString("sha256");
        String fileName = call.getString("fileName");
        if (!url) {
            call.reject("url is required");
            return;
        }
        if (fileName == null || fileName.isEmpty()) fileName = "stroke-patients-caregiver.apk";

        executor.execute(() -> {
            try {
                java.net.HttpURLConnection conn = (java.net.HttpURLConnection) new java.net.URL(url).openConnection();
                conn.setConnectTimeout(20000);
                conn.setReadTimeout(60000);
                conn.setRequestMethod("GET");
                conn.connect();
                int code = conn.getResponseCode();
                if (code != 200) {
                    call.reject("download_failed", "HTTP " + code);
                    return;
                }
                File dir = new File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS), "StrokePatients");
                if (!dir.exists() && !dir.mkdirs()) {
                    call.reject("download_failed", "cannot create download folder");
                    return;
                }
                File target = new File(dir, fileName);
                try (java.io.InputStream in = conn.getInputStream();
                     java.io.OutputStream out = new java.io.FileOutputStream(target)) {
                    byte[] buf = new byte[8192];
                    int n;
                    while ((n = in.read(buf)) > 0) out.write(buf, 0, n);
                }
                if (sha256 != null && !sha256.isEmpty()) {
                    String actual = sha256(target);
                    if (!actual.equalsIgnoreCase(sha256)) {
                        target.delete();
                        call.reject("checksum_mismatch", "downloaded file does not match the manifest");
                        return;
                    }
                }
                pendingFile = target;
                runOnMainThread(() -> {
                    JSObject ret = new JSObject();
                    ret.put("ok", true);
                    ret.put("path", target.getAbsolutePath());
                    ret.put("sha256", sha256 == null ? "" : sha256);
                    ret.put("install", true);
                    ret.put("message", "Download complete. Android will ask you to install.");
                    call.resolve(ret);
                });
            } catch (Exception e) {
                Log.e(TAG, "download failed", e);
                call.reject("download_failed", e.getMessage());
            }
        });
    }

    @PluginMethod
    public void install(PluginCall call) {
        File file = pendingFile;
        if (file == null || !file.exists()) {
            call.reject("no_file", "No downloaded APK to install");
            return;
        }
        try {
            Uri uri = FileProvider.getUriForFile(
                    getContext(),
                    getContext().getPackageName() + ".fileprovider",
                    file);
            Intent intent = new Intent(Intent.ACTION_VIEW)
                    .setDataAndType(uri, "application/vnd.android.package-archive")
                    .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
            startActivity(intent);
            JSObject ret = new JSObject();
            ret.put("ok", true);
            call.resolve(ret);
        } catch (Exception e) {
            Log.e(TAG, "install failed", e);
            call.reject("install_failed", e.getMessage());
        }
    }

    private static String sha256(File file) {
        try {
            MessageDigest md = MessageDigest.getInstance("SHA-256");
            try (java.io.InputStream in = new java.io.FileInputStream(file)) {
                byte[] buf = new byte[8192];
                int n;
                while ((n = in.read(buf)) > 0) md.update(buf, 0, n);
            }
            byte[] digest = md.digest();
            StringBuilder sb = new StringBuilder(digest.length * 2);
            for (byte b : digest) sb.append(String.format(Locale.US, "%02x", b));
            return sb.toString();
        } catch (Exception e) {
            throw new RuntimeException(e);
        }
    }
}