package com.cruzdoodelz.serverstudio;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import androidx.annotation.NonNull;
import androidx.work.Constraints;
import androidx.work.Data;
import androidx.work.ExistingPeriodicWorkPolicy;
import androidx.work.ExistingWorkPolicy;
import androidx.work.NetworkType;
import androidx.work.OneTimeWorkRequest;
import androidx.work.PeriodicWorkRequest;
import androidx.work.WorkManager;
import androidx.work.Worker;
import androidx.work.WorkerParameters;
import java.util.concurrent.TimeUnit;
import org.json.JSONArray;
import org.json.JSONObject;

/** Checks every PC for the alerts and the widget. One job for both, so neither hides a change from the other. */
public final class MonitorWorker extends Worker {
    static final String PERIODIC = "cds-monitor";

    public MonitorWorker(@NonNull Context context, @NonNull WorkerParameters params) {
        super(context, params);
    }

    /** Runs about every 15 minutes while alerts are on or a widget is placed, and not otherwise. */
    static void schedule(Context context) {
        boolean alerts = false;
        try {
            alerts = Vault.read(context).optBoolean("monitor", false);
        } catch (Exception ignored) {
            // Unreadable credentials: there is nothing to check with.
        }
        WorkManager work = WorkManager.getInstance(context);
        if (!alerts && StatusWidget.ids(context).length == 0) {
            work.cancelUniqueWork(PERIODIC);
            return;
        }
        Constraints online = new Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build();
        work.enqueueUniquePeriodicWork(PERIODIC, ExistingPeriodicWorkPolicy.UPDATE,
                new PeriodicWorkRequest.Builder(MonitorWorker.class, 15, TimeUnit.MINUTES).setConstraints(online).build());
    }

    /** One check now, asked for on the widget. Runs without coverage too, so the widget can say so. */
    static void once(Context context) {
        WorkManager.getInstance(context).enqueueUniqueWork("serverlab-check", ExistingWorkPolicy.KEEP,
                new OneTimeWorkRequest.Builder(MonitorWorker.class).setInputData(new Data.Builder().putBoolean("asked", true).build()).build());
    }

    private static SharedPreferences memory(Context context) {
        return context.getSharedPreferences("monitor-state", Context.MODE_PRIVATE);
    }

    private static String key(JSONObject connection) {
        return Integer.toHexString(connection.optString("token").hashCode());
    }

    /** When the latest background check failed, or 0. */
    static long failedAt(Context context, JSONObject connection) {
        return memory(context).getLong("failed-" + key(connection), 0);
    }

    @NonNull
    @Override
    public Result doWork() {
        Context context = getApplicationContext();
        try {
            check(context, getInputData().getBoolean("asked", false));
            return Result.success();
        } catch (Exception error) {
            return Result.failure();
        } finally {
            StatusWidget.redraw(context);
        }
    }

    static void check(Context context, boolean asked) throws Exception {
        JSONObject vault = Vault.read(context);
        boolean alerts = vault.optBoolean("monitor", false);
        JSONArray connections = vault.getJSONArray("connections");
        SharedPreferences memory = memory(context);
        for (int i = 0; i < connections.length(); i++) {
            JSONObject connection = connections.getJSONObject(i);
            String key = key(connection);
            String host = connection.optString("name", "Host");
            try {
                JSONObject status = Api.call(connection, "/v1/request", new JSONObject().put("method", "status"), false);
                if (alerts) compare(context, connection.optJSONObject("cache"), status);
                Vault.cache(context, connection, status);
                if (alerts && memory.getInt(key, 0) >= 2) notify(context, key, "Host is reachable again", host + " answered the latest check.");
                memory.edit().putInt(key, 0).remove("failed-" + key).apply();
            } catch (Exception error) {
                SharedPreferences.Editor edit = memory.edit().putLong("failed-" + key, System.currentTimeMillis());
                if (!asked) { // tapping the widget twice without coverage is not two missed checks
                    int failures = Math.min(100, memory.getInt(key, 0) + 1);
                    edit.putInt(key, failures);
                    // A network or access failure is not reported as a confirmed crash.
                    if (alerts && failures == 2) notify(context, key, "Cannot reach the host", host + " did not answer two checks in a row. The servers may still be running.");
                }
                edit.apply();
            }
        }
    }

    private static void compare(Context context, JSONObject old, JSONObject status) throws Exception {
        JSONArray previous = old == null ? null : old.optJSONArray("servers");
        if (previous == null) return;
        JSONArray servers = status.getJSONArray("servers");
        for (int n = 0; n < servers.length(); n++) {
            JSONObject current = servers.getJSONObject(n);
            for (int j = 0; j < previous.length(); j++) {
                JSONObject prior = previous.getJSONObject(j);
                if (prior.optString("id").equals(current.optString("id")) && prior.optBoolean("running") && !current.optBoolean("running")) {
                    notify(context, current.optString("id"), current.optString("name") + " is not running", planned(prior, status.optDouble("at", 0)));
                }
            }
        }
    }

    /** A planned restart can look like a stop, so the alert says what was due. */
    private static String planned(JSONObject prior, double now) {
        double due = prior.optDouble("restart_at", 0);
        if (!(due > 0) || due > now + 60 || now - due >= 1800) return "No stop was planned. Open ServerLab to check it.";
        return prior.optString("next_action").equals("stop")
                ? "It was stopped as planned."
                : "A planned stop or restart was due, so it may be starting again. Open ServerLab to check.";
    }

    private static void notify(Context context, String id, String title, String message) {
        try {
            NotificationManager manager = context.getSystemService(NotificationManager.class);
            manager.createNotificationChannel(new NotificationChannel(PERIODIC, "Server alerts", NotificationManager.IMPORTANCE_DEFAULT));
            PendingIntent open = PendingIntent.getActivity(context, 0, new Intent(context, MainActivity.class), PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
            manager.notify(id.hashCode(), new Notification.Builder(context, PERIODIC)
                    .setSmallIcon(R.drawable.ic_notification)
                    .setContentTitle(title)
                    .setContentText(message)
                    .setContentIntent(open)
                    .setAutoCancel(true)
                    .build());
        } catch (SecurityException ignored) {
            // Notifications were turned off in Android's settings.
        }
    }
}
