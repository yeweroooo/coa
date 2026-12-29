package com.kai.aroscompanion;

import android.accessibilityservice.AccessibilityService;
import android.accessibilityservice.GestureDescription;
import android.graphics.Path;
import android.os.Handler;
import android.os.Looper;
import android.util.DisplayMetrics;
import android.util.Log;

import java.util.Random;

public final class CommandCenter {
    private static final String TAG = "ArosCompanion";
    public static volatile AccessibilityService service;
    public static volatile OverlayManager overlay;
    public static volatile boolean running = false;
    public static volatile float targetX = -1f;
    public static volatile float targetY = -1f;

    private static final Handler MAIN = new Handler(Looper.getMainLooper());
    private static final Random RND = new Random();

    private static final Runnable TAP = new Runnable() {
        @Override
        public void run() {
            if (!running) return;
            tapNow();
            long delay = 2400 + RND.nextInt(2200);
            if (RND.nextInt(25) == 0) {
                delay += 2500 + RND.nextInt(4000);
            }
            MAIN.postDelayed(this, delay);
        }
    };

    private CommandCenter() {}

    public static void start() {
        if (service == null || targetX < 0f) return;
        running = true;
        MAIN.removeCallbacks(TAP);
        MAIN.postDelayed(TAP, 600 + RND.nextInt(700));
    }

    public static void stop() {
        running = false;
        MAIN.removeCallbacks(TAP);
    }

    private static void tapNow() {
        AccessibilityService s = service;
        if (s == null) {
            running = false;
            return;
        }
        DisplayMetrics dm = s.getResources().getDisplayMetrics();
        float x = targetX + (RND.nextFloat() - 0.5f) * 44f;
        float y = targetY + (RND.nextFloat() - 0.5f) * 44f;
        x = Math.max(4f, Math.min(x, dm.widthPixels - 4f));
        y = Math.max(4f, Math.min(y, dm.heightPixels - 4f));

        Path p = new Path();
        p.moveTo(x, y);
        long dur = 45 + RND.nextInt(45);
        GestureDescription.StrokeDescription st =
                new GestureDescription.StrokeDescription(p, 0, dur);
        GestureDescription gd = new GestureDescription.Builder().addStroke(st).build();
        boolean ok = s.dispatchGesture(gd,
                new AccessibilityService.GestureResultCallback() {
                    @Override
                    public void onCompleted(GestureDescription d) {}
                    @Override
                    public void onCancelled(GestureDescription d) {}
                }, null);
        Log.d(TAG, "tap " + x + "," + y + " ok=" + ok);
    }
}
