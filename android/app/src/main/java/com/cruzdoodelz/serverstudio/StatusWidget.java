package com.cruzdoodelz.serverstudio;

import android.app.PendingIntent;
import android.appwidget.AppWidgetManager;
import android.appwidget.AppWidgetProvider;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.os.Bundle;
import android.text.format.DateUtils;
import android.view.View;
import android.widget.RemoteViews;
import java.util.ArrayList;
import java.util.List;
import org.json.JSONArray;
import org.json.JSONObject;

/** Server status on the Home Screen. Only shows and refreshes; commands stay in the app. */
public final class StatusWidget extends AppWidgetProvider {
    private static final long STALE = 45 * 60 * 1000; // three missed checks
    private static final String REFRESH = "com.cruzdoodelz.serverstudio.REFRESH_WIDGET";

    /** One line: a server, or a PC without servers to show. */
    static final class Row {
        final String name;
        final String detail;
        final int color;

        Row(String name, String detail, int color) {
            this.name = name;
            this.detail = detail;
            this.color = color;
        }
    }

    static int[] ids(Context context) {
        return AppWidgetManager.getInstance(context).getAppWidgetIds(new ComponentName(context, StatusWidget.class));
    }

    /** Redraws from what is stored. Must never schedule work: that can make Android update the widget in a loop. */
    static void redraw(Context context) {
        AppWidgetManager manager = AppWidgetManager.getInstance(context);
        for (int id : ids(context)) manager.updateAppWidget(id, views(context, rowsFor(context, manager.getAppWidgetOptions(id)), false));
    }

    static int rowsFor(Context context, Bundle options) {
        int height = options.getInt(AppWidgetManager.OPTION_APPWIDGET_MAX_HEIGHT, 110);
        float line = Math.max(28, 21 * context.getResources().getConfiguration().fontScale);
        return Math.max(1, Math.min(8, (int) ((height - 56) / line)));
    }

    static RemoteViews views(Context context, int most, boolean checking) {
        RemoteViews root = new RemoteViews(context.getPackageName(), R.layout.widget);
        root.setOnClickPendingIntent(R.id.widget, PendingIntent.getActivity(context, 1,
                new Intent(context, MainActivity.class), PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE));
        root.setOnClickPendingIntent(R.id.refresh, PendingIntent.getBroadcast(context, 2,
                new Intent(context, StatusWidget.class).setAction(REFRESH), PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE));
        root.removeAllViews(R.id.rows);
        List<Row> rows = new ArrayList<>();
        String note;
        try {
            note = read(context, rows);
        } catch (Exception error) {
            note = "Open ServerLab to see the status";
        }
        boolean cut = rows.size() > most;
        int shown = cut ? Math.max(1, most - 1) : rows.size();
        for (int i = 0; i < shown; i++) root.addView(R.id.rows, row(context, rows.get(i)));
        if (cut) root.addView(R.id.rows, row(context, new Row("+" + (rows.size() - shown) + " more", "", 0)));
        root.setTextViewText(R.id.note, checking ? "Checking…" : note);
        root.setViewVisibility(R.id.refresh, rows.isEmpty() ? View.GONE : View.VISIBLE);
        return root;
    }

    private static RemoteViews row(Context context, Row row) {
        RemoteViews view = new RemoteViews(context.getPackageName(), R.layout.widget_row);
        view.setTextViewText(R.id.name, row.name);
        view.setTextViewText(R.id.detail, row.detail);
        if (!row.detail.isEmpty() && Character.isDigit(row.detail.charAt(0))) view.setContentDescription(R.id.detail, "Running, players: " + row.detail.replace(" · ⚠", ", warning").replace(" · ", ", "));
        if (row.color == 0) view.setViewVisibility(R.id.dot, View.INVISIBLE);
        else view.setInt(R.id.dot, "setColorFilter", row.color);
        return view;
    }

    /** Fills the rows, running servers first, and returns the line that says how old they are. */
    static String read(Context context, List<Row> rows) throws Exception {
        JSONArray connections = Vault.read(context).getJSONArray("connections");
        if (connections.length() == 0) return "Open ServerLab to connect a PC";
        List<Row> stopped = new ArrayList<>();
        long oldest = Long.MAX_VALUE;
        boolean lost = false;
        for (int i = 0; i < connections.length(); i++) {
            JSONObject connection = connections.getJSONObject(i);
            JSONObject cache = connection.optJSONObject("cache");
            JSONArray servers = cache == null ? null : cache.optJSONArray("servers");
            long at = connection.optLong("cached_at", 0);
            boolean known = servers != null && at > 0;
            boolean live = known && MonitorWorker.failedAt(context, connection) <= at && System.currentTimeMillis() - at < STALE;
            if (known) oldest = Math.min(oldest, at);
            if (!live) lost = true;
            if (!known) {
                stopped.add(new Row(connection.optString("name", "PC"), "No status yet", Ui.STOPPED));
                continue;
            }
            for (int n = 0; n < servers.length(); n++) {
                JSONObject server = servers.getJSONObject(n);
                boolean running = server.optBoolean("running");
                String detail = running ? "Running" : "Stopped";
                if (running && !server.isNull("players")) {
                    detail = Integer.toString(server.optInt("players"));
                    if (server.optInt("max_players") > 0) detail += " / " + server.optInt("max_players");
                }
                // Server FPS: rounds per second, thousands on an idle server, so shown as 19k.
                if (running && !server.isNull("fps")) {
                    double fps = server.optDouble("fps");
                    detail += " · " + (fps >= 1000 ? Math.round(fps / 1000) + "k" : Long.toString(Math.round(fps))) + " FPS";
                }
                boolean warning = !server.optString("warning").isEmpty();
                if (warning) detail += " · ⚠";
                int color = running && live ? (warning ? Ui.WARNING : Ui.ACCENT) : Ui.STOPPED;
                (running ? rows : stopped).add(new Row(server.optString("name"), detail, color));
            }
        }
        rows.addAll(stopped);
        if (oldest == Long.MAX_VALUE) return "No contact";
        // Always a point in time: the widget cannot count how long ago it was.
        int format = DateUtils.FORMAT_SHOW_TIME | (DateUtils.isToday(oldest) ? 0 : DateUtils.FORMAT_SHOW_DATE | DateUtils.FORMAT_ABBREV_MONTH);
        return (lost ? "No contact since " : "Updated ") + DateUtils.formatDateTime(context, oldest, format);
    }

    @Override
    public void onUpdate(Context context, AppWidgetManager manager, int[] ids) {
        redraw(context);
    }

    @Override
    public void onAppWidgetOptionsChanged(Context context, AppWidgetManager manager, int id, Bundle options) {
        manager.updateAppWidget(id, views(context, rowsFor(context, options), false));
    }

    @Override
    public void onEnabled(Context context) {
        MonitorWorker.schedule(context);
        MonitorWorker.once(context);
    }

    @Override
    public void onDisabled(Context context) {
        MonitorWorker.schedule(context);
    }

    @Override
    public void onReceive(Context context, Intent intent) {
        if (!REFRESH.equals(intent.getAction())) {
            super.onReceive(context, intent);
            return;
        }
        AppWidgetManager manager = AppWidgetManager.getInstance(context);
        for (int id : ids(context)) manager.updateAppWidget(id, views(context, rowsFor(context, manager.getAppWidgetOptions(id)), true));
        MonitorWorker.once(context);
    }
}
