package com.kai.aroscompanion;

import android.app.Activity;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.provider.Settings;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

public class MainActivity extends Activity {
    private TextView status;

    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        ScrollView sc = new ScrollView(this);
        LinearLayout ll = new LinearLayout(this);
        ll.setOrientation(LinearLayout.VERTICAL);
        int pad = (int) (16 * getResources().getDisplayMetrics().density);
        ll.setPadding(pad, pad, pad, pad);
        sc.addView(ll);

        TextView title = new TextView(this);
        title.setText("Aros Companion");
        title.setTextSize(22);
        title.setGravity(Gravity.CENTER);
        ll.addView(title);

        status = new TextView(this);
        status.setTextSize(14);
        status.setPadding(0, pad, 0, pad);
        ll.addView(status);

        Button b1 = new Button(this);
        b1.setText("1) Izin Overlay");
        b1.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) {
                Intent i = new Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
                        Uri.parse("package:" + getPackageName()));
                startActivity(i);
            }
        });
        ll.addView(b1);

        Button b2 = new Button(this);
        b2.setText("2) Buka Aksesibilitas");
        b2.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) {
                startActivity(new Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS));
            }
        });
        ll.addView(b2);

        Button b3 = new Button(this);
        b3.setText("3) Tampilkan Panel");
        b3.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) {
                if (CommandCenter.overlay != null) {
                    CommandCenter.overlay.show();
                } else {
                    Toast.makeText(MainActivity.this,
                            "Aktifkan aksesibilitas dulu", Toast.LENGTH_SHORT).show();
                }
            }
        });
        ll.addView(b3);

        TextView help = new TextView(this);
        help.setTextSize(13);
        help.setPadding(0, pad, 0, 0);
        help.setText("Cara pakai:\n"
                + "1. Kasih izin Overlay.\n"
                + "2. Aktifkan 'Aros Companion Tap' di Aksesibilitas.\n"
                + "   (Kalau tidak bisa di-toggle: Apps > Aros Companion > menu 3 titik > Allow restricted settings)\n"
                + "3. Buka game, panel AROS muncul. Tekan Pilih, tap titik tujuan di peta, lalu Start.\n"
                + "   Tap dikirim ulang dengan interval acak 2.4-4.6 dtk + jitter +/-22px, sesekali pause panjang.\n"
                + "4. Stop untuk berhenti, X untuk menutup panel.\n");
        ll.addView(help);

        setContentView(sc);
    }

    @Override
    protected void onResume() {
        super.onResume();
        boolean ov = Settings.canDrawOverlays(this);
        boolean acc = false;
        try {
            String en = Settings.Secure.getString(getContentResolver(),
                    "enabled_accessibility_services");
            String on = Settings.Secure.getString(getContentResolver(),
                    "accessibility_enabled");
            acc = "1".equals(on) && en != null && en.contains(getPackageName());
        } catch (Exception ignored) {}
        status.setText("Overlay: " + (ov ? "OK" : "belum") +
                "   Aksesibilitas: " + (acc ? "OK" : "belum") +
                "   Service: " + (CommandCenter.service != null ? "aktif" : "mati"));
    }
}
