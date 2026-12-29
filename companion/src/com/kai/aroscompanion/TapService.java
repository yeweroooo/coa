package com.kai.aroscompanion;

import android.accessibilityservice.AccessibilityService;
import android.content.Intent;
import android.view.accessibility.AccessibilityEvent;

public class TapService extends AccessibilityService {
    @Override
    protected void onServiceConnected() {
        super.onServiceConnected();
        CommandCenter.service = this;
        if (CommandCenter.overlay == null) {
            CommandCenter.overlay = new OverlayManager(this);
        }
        CommandCenter.overlay.show();
    }

    @Override
    public void onAccessibilityEvent(AccessibilityEvent event) {}

    @Override
    public void onInterrupt() {}

    @Override
    public boolean onUnbind(Intent intent) {
        CommandCenter.stop();
        if (CommandCenter.overlay != null) {
            CommandCenter.overlay.hide();
            CommandCenter.overlay = null;
        }
        CommandCenter.service = null;
        return super.onUnbind(intent);
    }
}
