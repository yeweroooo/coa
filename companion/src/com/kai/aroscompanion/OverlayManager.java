package com.kai.aroscompanion;

import android.accessibilityservice.AccessibilityService;
import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.PixelFormat;
import android.graphics.drawable.GradientDrawable;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.util.DisplayMetrics;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

public class OverlayManager {
    private final AccessibilityService svc;
    private final WindowManager wm;
    private LinearLayout panel;
    private View marker;
    private View picker;
    private TextView status;
    private Button startBtn;
    private final Handler MAIN = new Handler(Looper.getMainLooper());
    private final Runnable REFRESH = new Runnable() {
        @Override
        public void run() {
            updateStatus();
            MAIN.postDelayed(this, 500);
        }
    };

    public OverlayManager(AccessibilityService s) {
        svc = s;
        wm = (WindowManager) s.getSystemService(Context.WINDOW_SERVICE);
    }

    private int dp(int v) {
        return (int) TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v,
                svc.getResources().getDisplayMetrics());
    }

    private int overlayType() {
        return Build.VERSION.SDK_INT >= 26
                ? WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY
                : WindowManager.LayoutParams.TYPE_PHONE;
    }

    public void show() {
        if (panel != null) return;
        if (!Settings.canDrawOverlays(svc)) return;

        panel = new LinearLayout(svc);
        panel.setOrientation(LinearLayout.VERTICAL);
        int pad = dp(10);
        panel.setPadding(pad, pad, pad, pad);
        GradientDrawable bg = new GradientDrawable();
        bg.setColor(0xDD10151C);
        bg.setCornerRadius(dp(10));
        bg.setStroke(dp(1), 0xFF2A6FDB);
        panel.setBackground(bg);

        TextView title = new TextView(svc);
        title.setText("AROS  (drag)");
        title.setTextColor(Color.WHITE);
        title.setTextSize(12);
        title.setGravity(Gravity.CENTER);
        panel.addView(title);

        status = new TextView(svc);
        status.setTextColor(0xFFB8D4FF);
        status.setTextSize(11);
        status.setPadding(0, dp(4), 0, dp(4));
        panel.addView(status);

        LinearLayout row = new LinearLayout(svc);
        row.setOrientation(LinearLayout.HORIZONTAL);

        Button pick = new Button(svc);
        pick.setText("Pilih");
        pick.setTextSize(11);
        pick.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) { startPick(); }
        });
        row.addView(pick);

        startBtn = new Button(svc);
        startBtn.setText("Start");
        startBtn.setTextSize(11);
        startBtn.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) { toggle(); }
        });
        row.addView(startBtn);

        Button hide = new Button(svc);
        hide.setText("X");
        hide.setTextSize(11);
        hide.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) { hide(); }
        });
        row.addView(hide);

        panel.addView(row);

        final WindowManager.LayoutParams lp = new WindowManager.LayoutParams(
                WindowManager.LayoutParams.WRAP_CONTENT,
                WindowManager.LayoutParams.WRAP_CONTENT,
                overlayType(),
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE,
                PixelFormat.TRANSLUCENT);
        lp.gravity = Gravity.TOP | Gravity.START;
        lp.x = dp(8);
        lp.y = dp(160);

        title.setOnTouchListener(new View.OnTouchListener() {
            float dx, dy;
            @Override
            public boolean onTouch(View v, MotionEvent e) {
                switch (e.getActionMasked()) {
                    case MotionEvent.ACTION_DOWN:
                        dx = e.getRawX() - lp.x;
                        dy = e.getRawY() - lp.y;
                        return true;
                    case MotionEvent.ACTION_MOVE:
                        lp.x = (int) (e.getRawX() - dx);
                        lp.y = (int) (e.getRawY() - dy);
                        try { wm.updateViewLayout(panel, lp); } catch (Exception ignored) {}
                        return true;
                }
                return false;
            }
        });

        try {
            wm.addView(panel, lp);
        } catch (Exception e) {
            panel = null;
            return;
        }
        updateStatus();
        MAIN.removeCallbacks(REFRESH);
        MAIN.postDelayed(REFRESH, 500);
    }

    public void hide() {
        MAIN.removeCallbacks(REFRESH);
        removeView(panel);
        panel = null;
        removeView(marker);
        marker = null;
        removeView(picker);
        picker = null;
        CommandCenter.stop();
    }

    private void removeView(View v) {
        if (v == null) return;
        try { wm.removeView(v); } catch (Exception ignored) {}
    }

    private void updateStatus() {
        if (status == null) return;
        String tgt = CommandCenter.targetX < 0f ? "-" :
                ((int) CommandCenter.targetX + "," + (int) CommandCenter.targetY);
        status.setText("target: " + tgt + "  |  " +
                (CommandCenter.running ? "JALAN" : "diam"));
        if (startBtn != null) {
            startBtn.setText(CommandCenter.running ? "Stop" : "Start");
        }
    }

    private void toggle() {
        if (CommandCenter.running) {
            CommandCenter.stop();
        } else if (CommandCenter.targetX < 0f) {
            toast("Pilih titik dulu");
        } else {
            CommandCenter.start();
        }
        updateStatus();
    }

    private void toast(String s) {
        Toast.makeText(svc, s, Toast.LENGTH_SHORT).show();
    }

    private void startPick() {
        if (picker != null) return;
        picker = new View(svc);
        picker.setBackgroundColor(0x33000000);
        WindowManager.LayoutParams lp = new WindowManager.LayoutParams(
                WindowManager.LayoutParams.MATCH_PARENT,
                WindowManager.LayoutParams.MATCH_PARENT,
                overlayType(),
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE
                        | WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN,
                PixelFormat.TRANSLUCENT);
        lp.gravity = Gravity.TOP | Gravity.START;
        picker.setOnTouchListener(new View.OnTouchListener() {
            @Override
            public boolean onTouch(View v, MotionEvent e) {
                if (e.getActionMasked() == MotionEvent.ACTION_DOWN) {
                    float x = e.getRawX();
                    float y = e.getRawY();
                    removeView(picker);
                    picker = null;
                    setTarget(x, y);
                }
                return true;
            }
        });
        try {
            wm.addView(picker, lp);
            toast("Tap tujuan di peta");
        } catch (Exception e) {
            picker = null;
        }
    }

    private void setTarget(float x, float y) {
        CommandCenter.stop();
        CommandCenter.targetX = x;
        CommandCenter.targetY = y;
        removeView(marker);
        int size = dp(64);
        View m = new View(svc) {
            private final Paint ring = makePaint(0xFFFF3B30, 3f, Paint.Style.STROKE);
            private final Paint dot = makePaint(0xFFFF3B30, 0f, Paint.Style.FILL);
            private final Paint cross = makePaint(0xCCFF3B30, 2f, Paint.Style.STROKE);

            private Paint makePaint(int c, float w, Paint.Style st) {
                Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
                p.setColor(c);
                p.setStrokeWidth(dp(2) * w / 2f);
                p.setStyle(st);
                if (st == Paint.Style.STROKE) {
                    p.setStrokeWidth(dp(2));
                }
                return p;
            }

            @Override
            protected void onDraw(Canvas c) {
                super.onDraw(c);
                float cx = getWidth() / 2f;
                float cy = getHeight() / 2f;
                c.drawCircle(cx, cy, dp(22), ring);
                c.drawCircle(cx, cy, dp(5), dot);
                c.drawLine(cx - dp(30), cy, cx - dp(10), cy, cross);
                c.drawLine(cx + dp(10), cy, cx + dp(30), cy, cross);
                c.drawLine(cx, cy - dp(30), cx, cy - dp(10), cross);
                c.drawLine(cx, cy + dp(10), cx, cy + dp(30), cross);
            }
        };
        WindowManager.LayoutParams lp = new WindowManager.LayoutParams(
                size, size, overlayType(),
                WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE
                        | WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE
                        | WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN,
                PixelFormat.TRANSLUCENT);
        lp.gravity = Gravity.TOP | Gravity.START;
        lp.x = (int) x - size / 2;
        lp.y = (int) y - size / 2;
        try {
            wm.addView(m, lp);
            marker = m;
        } catch (Exception ignored) {}
        updateStatus();
        toast("Target diset");
    }

    public void hideMarkerOnly() {
        removeView(marker);
        marker = null;
    }
}
