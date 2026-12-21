package com.example.calltranscriber;

import android.app.Activity;
import android.content.Intent;
import android.content.res.AssetFileDescriptor;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.media.MediaCodec;
import android.media.MediaExtractor;
import android.media.MediaFormat;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;
import android.util.TypedValue;
import android.view.Gravity;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import com.k2fsa.sherpa.onnx.FeatureConfig;
import com.k2fsa.sherpa.onnx.OfflineModelConfig;
import com.k2fsa.sherpa.onnx.OfflineParaformerModelConfig;
import com.k2fsa.sherpa.onnx.OfflinePunctuation;
import com.k2fsa.sherpa.onnx.OfflinePunctuationConfig;
import com.k2fsa.sherpa.onnx.OfflinePunctuationModelConfig;
import com.k2fsa.sherpa.onnx.OfflineRecognizer;
import com.k2fsa.sherpa.onnx.OfflineRecognizerConfig;
import com.k2fsa.sherpa.onnx.OfflineRecognizerResult;
import com.k2fsa.sherpa.onnx.OfflineStream;

import java.io.File;
import java.io.ByteArrayOutputStream;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.io.PrintWriter;
import java.io.StringWriter;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.List;

public class MainActivity extends Activity {
    private static final String TAG = "CallTranscriber";
    private static final int TARGET_SR = 16000;

    private final Handler main = new Handler(Looper.getMainLooper());
    private OfflineRecognizer recognizer;
    private OfflinePunctuation punc;
    private TextView statusView;
    private LinearLayout transcriptView;
    private ScrollView scrollView;
    private Button pickButton;
    private boolean busy = false;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        installCrashHandler();
        buildUi();
        String last = readLastCrash();
        if (last != null) {
            statusView.setText("上次运行崩溃，已保存日志，请告知开发者：\n" + last);
        }
    }

    // ---------------- UI ----------------
    private void buildUi() {
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(Color.parseColor("#F4F5F7"));

        TextView title = new TextView(this);
        title.setText("通话转写");
        title.setTextSize(24);
        title.setTextColor(Color.WHITE);
        title.setTypeface(null, Typeface.BOLD);
        title.setPadding(dp(20), dp(22), dp(20), dp(4));
        title.setBackgroundColor(Color.parseColor("#1D4ED8"));
        root.addView(title, lp(-1, -2));

        TextView subtitle = new TextView(this);
        subtitle.setText("本地离线识别 · 自动区分通话双方");
        subtitle.setTextSize(13);
        subtitle.setTextColor(Color.parseColor("#DBEAFE"));
        subtitle.setPadding(dp(20), 0, dp(20), dp(20));
        subtitle.setBackgroundColor(Color.parseColor("#1D4ED8"));
        root.addView(subtitle, lp(-1, -2));

        LinearLayout body = new LinearLayout(this);
        body.setOrientation(LinearLayout.VERTICAL);
        body.setPadding(dp(14), dp(14), dp(14), dp(14));

        pickButton = new Button(this);
        pickButton.setText("选择通话录音并转写");
        pickButton.setTextSize(17);
        pickButton.setTextColor(Color.WHITE);
        pickButton.setAllCaps(false);
        pickButton.setBackground(rounded(Color.parseColor("#2563EB"), dp(14)));
        pickButton.setOnClickListener(v -> openPicker());
        body.addView(pickButton, lp(-1, dp(54)));

        statusView = new TextView(this);
        statusView.setText("支持 AAC / AMR / M4A / MP3 / WAV / OPUS / FLAC");
        statusView.setTextSize(13);
        statusView.setTextColor(Color.parseColor("#2563EB"));
        statusView.setPadding(dp(4), dp(12), dp(4), dp(8));
        body.addView(statusView, lp(-1, -2));

        scrollView = new ScrollView(this);
        transcriptView = new LinearLayout(this);
        transcriptView.setOrientation(LinearLayout.VERTICAL);
        scrollView.addView(transcriptView, lp(-1, -2));
        body.addView(scrollView, lp(-1, 0, 1f));

        root.addView(body, lp(-1, 0, 1f));
        setContentView(root);
    }

    private GradientDrawable rounded(int color, int radius) {
        GradientDrawable d = new GradientDrawable();
        d.setColor(color);
        d.setCornerRadius(radius);
        return d;
    }

    private void openPicker() {
        if (busy) return;
        Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        intent.addCategory(Intent.CATEGORY_OPENABLE);
        intent.setType("audio/*");
        intent.putExtra(Intent.EXTRA_MIME_TYPES, new String[]{
                "audio/*", "application/octet-stream"
        });
        startActivityForResult(intent, 1);
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == 1 && resultCode == RESULT_OK && data != null && data.getData() != null) {
            final Uri uri = data.getData();
            busy = true;
            pickButton.setText("处理中…");
            status("正在解码音频…");
            transcriptView.removeAllViews();
            new Thread(() -> runTranscribe(uri)).start();
        }
    }

    // ---------------- flow ----------------
    private void runTranscribe(Uri uri) {
        File pcmFile = null;
        try {
            PcmInfo info = decodeToPcmFile(uri);
            pcmFile = info.file;
            status("解码完成，开始识别…");
            List<Seg> segs = transcribePcm(info);
            Collections.sort(segs, (a, b) -> Float.compare(a.start, b.start));
            final List<Seg> finalSegs = segs;
            main.post(() -> {
                render(finalSegs);
                status("完成，共 " + finalSegs.size() + " 句");
                pickButton.setText("选择通话录音并转写");
                busy = false;
            });
        } catch (Exception e) {
            Log.e(TAG, "transcribe error", e);
            final String msg = e.getMessage();
            main.post(() -> {
                status("转写失败：" + (msg == null ? e.toString() : msg));
                pickButton.setText("选择通话录音并转写");
                busy = false;
            });
        } finally {
            if (pcmFile != null) pcmFile.delete();
        }
    }

    private synchronized OfflineRecognizer getRecognizer() {
        if (recognizer != null) return recognizer;
        OfflineParaformerModelConfig para = new OfflineParaformerModelConfig();
        para.setModel("model/model.int8.onnx");

        OfflineModelConfig model = new OfflineModelConfig();
        model.setParaformer(para);
        model.setTokens("model/tokens.txt");
        model.setNumThreads(4);
        model.setDebug(false);

        FeatureConfig feat = new FeatureConfig();
        feat.setSampleRate(TARGET_SR);
        feat.setFeatureDim(80);

        OfflineRecognizerConfig cfg = new OfflineRecognizerConfig();
        cfg.setFeatConfig(feat);
        cfg.setModelConfig(model);
        cfg.setDecodingMethod("greedy_search");

        recognizer = new OfflineRecognizer(getAssets(), cfg);
        return recognizer;
    }

    private synchronized OfflinePunctuation getPunc() {
        if (punc != null) return punc;
        OfflinePunctuationModelConfig m = new OfflinePunctuationModelConfig();
        m.setCtTransformer("model/punc.onnx");
        m.setNumThreads(2);
        m.setDebug(false);
        OfflinePunctuationConfig cfg = new OfflinePunctuationConfig(m);
        punc = new OfflinePunctuation(getAssets(), cfg);
        return punc;
    }

    // ---------------- decode ----------------
    private PcmInfo decodeToPcmFile(Uri uri) throws IOException {
        String name = queryName(uri);
        AssetFileDescriptor afd = getContentResolver().openAssetFileDescriptor(uri, "r");
        if (afd == null) throw new IOException("无法读取所选文件");
        try {
            File out = new File(getCacheDir(), "audio_" + System.currentTimeMillis() + ".pcm");
            if (name != null && name.toLowerCase().endsWith(".wav")) {
                return handleWav(afd, out);
            }
            return handleCompressed(afd, out);
        } finally {
            try { afd.close(); } catch (IOException ignored) {}
        }
    }

    private String queryName(Uri uri) {
        String last = uri.getLastPathSegment();
        if (last == null) return null;
        int i = last.lastIndexOf('/');
        return i >= 0 ? last.substring(i + 1) : last;
    }

    private PcmInfo handleCompressed(AssetFileDescriptor afd, File out) throws IOException {
        MediaExtractor ex = new MediaExtractor();
        ex.setDataSource(afd.getFileDescriptor(), afd.getStartOffset(), afd.getLength());
        int track = -1;
        MediaFormat fmt = null;
        String mime = null;
        for (int i = 0; i < ex.getTrackCount(); i++) {
            MediaFormat f = ex.getTrackFormat(i);
            String m = f.getString(MediaFormat.KEY_MIME);
            if (m != null && m.startsWith("audio/")) {
                track = i;
                fmt = f;
                mime = m;
                break;
            }
        }
        if (track < 0) throw new IOException("未找到音频轨道");
        ex.selectTrack(track);
        int srcRate = fmt.containsKey(MediaFormat.KEY_SAMPLE_RATE) ? fmt.getInteger(MediaFormat.KEY_SAMPLE_RATE) : TARGET_SR;
        int srcCh = fmt.containsKey(MediaFormat.KEY_CHANNEL_COUNT) ? fmt.getInteger(MediaFormat.KEY_CHANNEL_COUNT) : 1;

        MediaCodec codec = MediaCodec.createDecoderByType(mime);
        codec.configure(fmt, null, null, 0);
        codec.start();
        OutputStream os = new FileOutputStream(out);
        MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
        boolean inputDone = false, outputDone = false;
        while (!outputDone) {
            if (!inputDone) {
                int inIdx = codec.dequeueInputBuffer(10000);
                if (inIdx >= 0) {
                    ByteBuffer ib = codec.getInputBuffer(inIdx);
                    int n = ex.readSampleData(ib, 0);
                    if (n < 0) {
                        codec.queueInputBuffer(inIdx, 0, 0, 0, MediaCodec.BUFFER_FLAG_END_OF_STREAM);
                        inputDone = true;
                    } else {
                        codec.queueInputBuffer(inIdx, 0, n, ex.getSampleTime(), 0);
                        ex.advance();
                    }
                }
            }
            int outIdx = codec.dequeueOutputBuffer(info, 10000);
            while (outIdx >= 0) {
                if ((info.flags & MediaCodec.BUFFER_FLAG_CODEC_CONFIG) != 0) info.size = 0;
                if (info.size > 0) {
                    ByteBuffer ob = codec.getOutputBuffer(outIdx);
                    if (ob != null) {
                        byte[] chunk = new byte[info.size];
                        ob.position(info.offset);
                        ob.get(chunk, 0, info.size);
                        os.write(chunk);
                    }
                }
                codec.releaseOutputBuffer(outIdx, false);
                if ((info.flags & MediaCodec.BUFFER_FLAG_END_OF_STREAM) != 0) outputDone = true;
                outIdx = codec.dequeueOutputBuffer(info, 0);
            }
        }
        codec.stop();
        codec.release();
        ex.release();
        os.close();
        return new PcmInfo(out, srcRate, srcCh);
    }

    private PcmInfo handleWav(AssetFileDescriptor afd, File out) throws IOException {
        InputStream in = afd.createInputStream();
        byte[] riff = readN(in, 12);
        if (!(riff[0] == 'R' && riff[1] == 'I' && riff[2] == 'F' && riff[3] == 'F'
                && riff[8] == 'W' && riff[9] == 'A' && riff[10] == 'V' && riff[11] == 'E')) {
            throw new IOException("不支持的 WAV 文件");
        }
        int channels = 1, rate = TARGET_SR, bits = 16;
        byte[] data = null;
        while (true) {
            byte[] ck = readN(in, 8);
            if (ck.length < 8) break;
            int size = (int) u32(ck, 4);
            String id = new String(ck, 0, 4, "US-ASCII");
            if ("fmt ".equals(id)) {
                byte[] fmt = readN(in, Math.min(size, 16));
                int format = u16(fmt, 0);
                channels = u16(fmt, 2);
                rate = (int) u32(fmt, 4);
                bits = u16(fmt, 14);
                if (format != 1 || (bits != 8 && bits != 16)) {
                    throw new IOException("仅支持 8/16 位 PCM WAV");
                }
                skipN(in, size - Math.min(size, 16));
            } else if ("data".equals(id)) {
                data = readN(in, size);
            } else {
                skipN(in, size + (size & 1));
            }
        }
        if (data == null) throw new IOException("WAV 中没有音频数据");
        OutputStream os = new FileOutputStream(out);
        if (bits == 16) {
            os.write(data);
        } else {
            ByteBuffer bb = ByteBuffer.allocate(data.length * 2).order(ByteOrder.LITTLE_ENDIAN);
            for (byte b : data) {
                int v = (b & 0xFF) - 128;
                bb.putShort((short) (v << 8));
            }
            os.write(bb.array());
        }
        os.close();
        in.close();
        return new PcmInfo(out, rate, channels);
    }

    private static byte[] readN(InputStream in, int n) throws IOException {
        byte[] b = new byte[n];
        int off = 0;
        while (off < n) {
            int r = in.read(b, off, n - off);
            if (r < 0) break;
            off += r;
        }
        if (off == n) return b;
        byte[] r = new byte[off];
        System.arraycopy(b, 0, r, 0, off);
        return r;
    }

    private static void skipN(InputStream in, long n) throws IOException {
        long left = n;
        while (left > 0) {
            long s = in.skip(left);
            if (s <= 0) break;
            left -= s;
        }
    }

    private static int u16(byte[] b, int off) {
        return (b[off] & 0xFF) | ((b[off + 1] & 0xFF) << 8);
    }

    private static long u32(byte[] b, int off) {
        return (b[off] & 0xFFL) | ((b[off + 1] & 0xFFL) << 8) | ((b[off + 2] & 0xFFL) << 16) | ((b[off + 3] & 0xFFL) << 24);
    }

    // ---------------- ASR over segmented PCM ----------------
    private List<Seg> transcribePcm(PcmInfo info) throws IOException {
        OfflineRecognizer rec = getRecognizer();
        float[][] chans = loadResample(info);
        List<Seg> all = new ArrayList<>();
        for (int c = 0; c < chans.length; c++) {
            float[] mono = chans[c];
            List<float[]> vads = vadSegments(mono, TARGET_SR);
            for (float[] seg : vads) {
                int a = (int) (seg[0] * TARGET_SR);
                int b = Math.min((int) (seg[1] * TARGET_SR), mono.length);
                if (b - a < TARGET_SR / 10) continue;
                float[] samples = Arrays.copyOfRange(mono, a, b);
                OfflineStream stream = rec.createStream();
                stream.acceptWaveform(samples, TARGET_SR);
                rec.decode(stream);
                OfflineRecognizerResult r = rec.getResult(stream);
                String text = puncify(r.getText());
                for (String sentence : splitPunc(text)) {
                    all.add(new Seg(seg[0], seg[1], sentence, c));
                }
            }
        }
        return all;
    }

    private float[][] loadResample(PcmInfo info) throws IOException {
        FileInputStream in = new FileInputStream(info.file);
        int ch = info.channels;
        int srcRate = info.sampleRate;
        double ratio = (double) srcRate / TARGET_SR;
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        byte[] buf = new byte[64 * 1024];
        int n;
        while ((n = in.read(buf)) > 0) bytes.write(buf, 0, n);
        in.close();
        byte[] all = bytes.toByteArray();
        short[] shorts = new short[all.length / 2];
        ByteBuffer.wrap(all).order(ByteOrder.LITTLE_ENDIAN).asShortBuffer().get(shorts);
        int frames = shorts.length / ch;
        int outFrames = Math.max(1, (int) (frames / ratio));
        float[][] chans = new float[ch][outFrames];
        for (int c = 0; c < ch; c++) {
            for (int o = 0; o < outFrames; o++) {
                double pos = o * ratio;
                int i0 = Math.min((int) pos, frames - 1);
                int i1 = Math.min(i0 + 1, frames - 1);
                double frac = pos - i0;
                chans[c][o] = (float) ((shorts[i0 * ch + c] * (1.0 - frac) + shorts[i1 * ch + c] * frac) / 32768.0);
            }
        }
        return chans;
    }

    private static List<float[]> vadSegments(float[] mono, int sr) {
        List<float[]> out = new ArrayList<>();
        int win = sr / 50; // 20ms
        int n = mono.length / win;
        if (n < 1) return out;
        boolean[] voice = new boolean[n];
        for (int i = 0; i < n; i++) {
            double sum = 0;
            int base = i * win;
            for (int j = 0; j < win; j++) {
                float v = mono[base + j];
                sum += v * v;
            }
            voice[i] = Math.sqrt(sum / win) > 0.008;
        }
        int minSil = sr / 40; // 25ms frames gap merge? keep simple: merge gaps <= 0.35s
        int minSilFrames = (int) (0.35 * sr / win);
        int minDurFrames = (int) (0.25 * sr / win);
        int padFrames = (int) (0.15 * sr / win);
        int i = 0;
        while (i < n) {
            if (!voice[i]) { i++; continue; }
            int j = i;
            while (j < n && voice[j]) j++;
            int start = i, end = j;
            // 向后合并过近的段
            i = j;
            out.add(new float[]{start, end});
        }
        // merge
        List<float[]> merged = new ArrayList<>();
        for (float[] s : out) {
            if (merged.isEmpty() || s[0] - merged.get(merged.size() - 1)[1] > minSilFrames) {
                merged.add(s);
            } else {
                merged.get(merged.size() - 1)[1] = s[1];
            }
        }
        List<float[]> result = new ArrayList<>();
        for (float[] s : merged) {
            if (s[1] - s[0] < minDurFrames) continue;
            int a = Math.max(0, (int) s[0] - padFrames);
            int b = Math.min(n, (int) s[1] + padFrames);
            result.add(new float[]{a * win / (float) sr, b * win / (float) sr});
        }
        return result;
    }

    private String puncify(String raw) {
        try {
            return getPunc().addPunctuation(raw);
        } catch (Throwable ignored) {
            return raw;
        }
    }

    private static List<String> splitPunc(String text) {
        List<String> out = new ArrayList<>();
        StringBuilder cur = new StringBuilder();
        for (int i = 0; i < text.length(); i++) {
            char ch = text.charAt(i);
            cur.append(ch);
            if ("。！？!?；;…".indexOf(ch) >= 0) {
                String s = cur.toString().trim();
                if (!s.isEmpty()) out.add(s);
                cur.setLength(0);
            }
        }
        String s = cur.toString().trim();
        if (!s.isEmpty()) out.add(s);
        return out;
    }

    // ---------------- sentence split ----------------
    private static boolean isContentChar(char ch) {
        return !Character.isWhitespace(ch) && "，。！？!?；;：:、,…·".indexOf(ch) < 0;
    }

    private static boolean isSentenceEnder(char ch) {
        return "。！？!?；;…".indexOf(ch) >= 0;
    }

    private static List<Seg> splitSentences(String text, float[] ts) {
        List<Seg> out = new ArrayList<>();
        if (text == null || text.trim().isEmpty()) return out;
        if (ts == null || ts.length == 0) {
            out.add(new Seg(0, 0, text.trim(), 0));
            return out;
        }
        StringBuilder cur = new StringBuilder();
        float start = 0, end = 0;
        boolean haveStart = false;
        int ti = 0;
        for (int i = 0; i < text.length(); i++) {
            char ch = text.charAt(i);
            if (Character.isWhitespace(ch)) continue;
            if (isContentChar(ch)) {
                if (!haveStart) {
                    start = ti * 2 < ts.length ? ts[ti * 2] : 0;
                    haveStart = true;
                }
                if (ti * 2 + 1 < ts.length) end = ts[ti * 2 + 1];
                cur.append(ch);
                ti++;
            } else {
                cur.append(ch);
            }
            if (isSentenceEnder(ch)) {
                String s = cur.toString().trim();
                if (!s.isEmpty()) out.add(new Seg(start, Math.max(end, start), s, 0));
                cur.setLength(0);
                haveStart = false;
            }
        }
        String s = cur.toString().trim();
        if (!s.isEmpty()) out.add(new Seg(start, Math.max(end, start), s, 0));
        return out;
    }

    // ---------------- crash log ----------------
    private void installCrashHandler() {
        final File dir = getFilesDir();
        Thread.setDefaultUncaughtExceptionHandler((t, e) -> {
            try {
                StringWriter sw = new StringWriter();
                e.printStackTrace(new PrintWriter(sw));
                File f = new File(dir, "crash.log");
                FileOutputStream os = new FileOutputStream(f);
                os.write(sw.toString().getBytes("UTF-8"));
                os.close();
            } catch (Throwable ignored) {}
            android.os.Process.killProcess(android.os.Process.myPid());
            System.exit(2);
        });
    }

    private String readLastCrash() {
        try {
            File f = new File(getFilesDir(), "crash.log");
            if (!f.exists()) return null;
            FileInputStream in = new FileInputStream(f);
            byte[] b = new byte[(int) Math.min(f.length(), 2000)];
            int n = in.read(b);
            in.close();
            f.delete();
            return new String(b, 0, n, "UTF-8");
        } catch (Throwable e) {
            return null;
        }
    }

    // ---------------- render ----------------
    private void status(String s) {
        main.post(() -> statusView.setText(s));
    }

    private void render(List<Seg> segs) {
        transcriptView.removeAllViews();
        int[] colors = {0xFF2563EB, 0xFF059669};
        String[] labels = {"通话者1", "通话者2"};
        for (Seg s : segs) {
            LinearLayout row = new LinearLayout(this);
            row.setOrientation(LinearLayout.VERTICAL);
            row.setPadding(dp(14), dp(12), dp(14), dp(12));
            row.setBackground(rounded(s.speaker == 0 ? Color.parseColor("#EFF6FF") : Color.parseColor("#ECFDF5"), dp(12)));
            int color = colors[s.speaker % colors.length];

            TextView head = new TextView(this);
            String label = s.speaker < labels.length ? labels[s.speaker] : ("通话者" + (s.speaker + 1));
            head.setText(label + "  " + fmt(s.start));
            head.setTextSize(13);
            head.setTextColor(color);
            head.setTypeface(null, Typeface.BOLD);
            row.addView(head, lp(-1, -2));

            TextView body = new TextView(this);
            body.setText(s.text);
            body.setTextSize(16);
            body.setTextColor(Color.parseColor("#111827"));
            body.setLineSpacing(dp(3), 1.2f);
            row.addView(body, lp(-1, -2));

            LinearLayout.LayoutParams p = lp(-1, -2);
            p.setMargins(0, 0, 0, dp(10));
            transcriptView.addView(row, p);
        }
    }

    private static String fmt(float sec) {
        int s = (int) sec;
        int h = s / 3600, m = (s % 3600) / 60, ss = s % 60;
        return String.format("%02d:%02d:%02d", h, m, ss);
    }

    private int dp(int v) {
        return (int) TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v, getResources().getDisplayMetrics());
    }

    private LinearLayout.LayoutParams lp(int w, int h) {
        return new LinearLayout.LayoutParams(w, h);
    }

    private LinearLayout.LayoutParams lp(int w, int h, float weight) {
        return new LinearLayout.LayoutParams(w, h, weight);
    }

    private static class PcmInfo {
        File file;
        int sampleRate;
        int channels;

        PcmInfo(File file, int sampleRate, int channels) {
            this.file = file;
            this.sampleRate = sampleRate;
            this.channels = channels;
        }
    }

    private static class Seg {
        float start;
        float end;
        String text;
        int speaker;

        Seg(float start, float end, String text, int speaker) {
            this.start = start;
            this.end = end;
            this.text = text;
            this.speaker = speaker;
        }
    }
}

