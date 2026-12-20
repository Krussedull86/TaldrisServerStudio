package com.cruzdoodelz.serverstudio;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.text.Editable;
import android.text.InputFilter;
import android.text.InputType;
import android.text.TextWatcher;
import android.text.format.DateFormat;
import android.view.View;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Switch;
import android.widget.TextView;
import android.widget.Toast;
import com.google.zxing.integration.android.IntentIntegrator;
import com.google.zxing.integration.android.IntentResult;
import java.util.Collections;
import java.util.Date;
import java.util.Locale;
import java.util.UUID;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/** Servers, Activity and Connection for one paired Windows host at a time. */
public final class MainActivity extends Activity {
    private static final int SERVERS = 0;
    private static final int ACTIVITY = 1;
    private static final int CONNECTION = 2;
    /** Commands need a status answer newer than this, so they never act on an old picture. */
    private static final long FRESH_MS = 35000;

    private final ExecutorService network = Executors.newSingleThreadExecutor();
    private final Handler handler = new Handler(Looper.getMainLooper());
    private Ui ui;

    private JSONObject connection;
    private JSONObject lastStatus;
    private boolean connected;
    private boolean fetching;
    private boolean busy;
    private boolean foreground;
    private long lastContact;
    private long lastContactElapsed;
    private long latency;
    private double serverTime;
    private String failure = "";
    private String filter = "";

    private int page = SERVERS;
    private LinearLayout content;
    private ScrollView scroll;
    private LinearLayout header;
    private LinearLayout cards;
    private TextView[] tabs;
    private EditText invitation;

    private final Runnable refreshLoop = new Runnable() {
        @Override
        public void run() {
            if (!foreground) return;
            refresh();
            handler.postDelayed(this, 10000);
        }
    };

    private interface Work {
        void run() throws Exception;
    }

    // Lifecycle

    @Override
    public void onCreate(Bundle state) {
        super.onCreate(state);
        ui = new Ui(this);
        home();
    }

    @Override
    public void onResume() {
        super.onResume();
        foreground = true;
        handler.removeCallbacks(refreshLoop);
        handler.postDelayed(refreshLoop, 500);
    }

    @Override
    public void onPause() {
        super.onPause();
        foreground = false;
        handler.removeCallbacks(refreshLoop);
        StatusWidget.redraw(this); // the app may have fetched a newer status, or forgotten a PC
    }

    @Override
    public void onDestroy() {
        super.onDestroy();
        network.shutdownNow();
    }

    @Override
    public void onBackPressed() {
        if (connection == null && hasConnections()) home();
        else if (connection != null && page != SERVERS) show(SERVERS);
        else super.onBackPressed();
    }

    private void post(Runnable action) {
        handler.post(() -> {
            if (!isFinishing() && !isDestroyed()) action.run();
        });
    }

    private void guard(Work work) {
        try {
            work.run();
        } catch (Exception error) {
            error(error);
        }
    }

    private void error(Exception error) {
        if (isFinishing() || isDestroyed()) return;
        String message = error.getMessage();
        dialog("Something went wrong")
                .setMessage(message == null ? "The request could not be completed." : message)
                .setPositiveButton("OK", null)
                .show();
    }

    private AlertDialog.Builder dialog(String title) {
        return new AlertDialog.Builder(this).setTitle(title);
    }

    private LinearLayout dialogBody() {
        LinearLayout body = ui.column();
        body.setPadding(ui.dp(24), ui.dp(12), ui.dp(24), ui.dp(4));
        return body;
    }

    // Frame

    private LinearLayout frame() {
        LinearLayout root = ui.column();
        root.setBackgroundColor(Ui.BACKGROUND);
        root.setOnApplyWindowInsetsListener((view, insets) -> {
            view.setPadding(
                    insets.getSystemWindowInsetLeft(),
                    insets.getSystemWindowInsetTop(),
                    insets.getSystemWindowInsetRight(),
                    insets.getSystemWindowInsetBottom());
            return insets;
        });
        header = ui.column();
        header.setPadding(ui.dp(20), ui.dp(14), ui.dp(12), ui.dp(10));
        root.addView(header, new LinearLayout.LayoutParams(-1, -2));
        scroll = new ScrollView(this);
        content = ui.column();
        content.setPadding(ui.dp(16), 0, ui.dp(16), ui.dp(24));
        scroll.addView(content);
        root.addView(scroll, new LinearLayout.LayoutParams(-1, 0, 1));
        setContentView(root);
        return root;
    }

    private void home() {
        guard(() -> {
            JSONObject vault = Vault.read(this);
            JSONArray all = vault.getJSONArray("connections");
            if (all.length() == 0) {
                pairScreen();
                return;
            }
            int active = Math.max(0, Math.min(vault.optInt("active", 0), all.length() - 1));
            connection = all.getJSONObject(active);
            connected = false;
            fetching = false;
            lastContact = 0;
            lastContactElapsed = 0;
            serverTime = 0;
            failure = "";
            filter = "";
            lastStatus = connection.optJSONObject("cache");
            LinearLayout root = frame();
            LinearLayout bar = ui.row();
            bar.setBackgroundColor(Ui.SURFACE);
            tabs = new TextView[] {
                ui.tab("Servers", R.drawable.ic_servers, () -> show(SERVERS)),
                ui.tab("Activity", R.drawable.ic_activity, () -> show(ACTIVITY)),
                ui.tab("Connection", R.drawable.ic_connection, () -> show(CONNECTION)),
            };
            for (TextView tab : tabs) bar.addView(tab, new LinearLayout.LayoutParams(0, -2, 1));
            root.addView(bar, new LinearLayout.LayoutParams(-1, -2));
            show(SERVERS);
            refresh();
        });
    }

    private void show(int target) {
        page = target;
        for (int i = 0; i < tabs.length; i++) ui.selectTab(tabs[i], i == target);
        scroll.scrollTo(0, 0);
        draw();
    }

    /** Redraws the visible page from the last known status. */
    private void draw() {
        if (connection == null) return;
        drawHeader();
        int position = scroll.getScrollY();
        View focus = getCurrentFocus();
        if (page == SERVERS && cards != null && focus instanceof EditText && cards.getParent() == content) {
            drawCards(); // keep the search field while typing
            return;
        }
        content.removeAllViews();
        if (page == SERVERS) drawServers();
        else if (page == ACTIVITY) drawActivity();
        else drawConnection();
        scroll.post(() -> scroll.scrollTo(0, position));
    }

    private boolean fresh() {
        return connected && SystemClock.elapsedRealtime() - lastContactElapsed < FRESH_MS;
    }

    private void drawHeader() {
        header.removeAllViews();
        LinearLayout line = ui.row();
        line.addView(ui.title(connection.optString("name", "Server host"), 22), new LinearLayout.LayoutParams(0, -2, 1));
        if (connectionCount() > 1) line.addView(ui.button("Switch host", Ui.Kind.LINK, this::hosts));
        header.addView(line);
        String state;
        int color = Ui.WARNING;
        if (fresh()) {
            state = "Connected";
            color = Ui.ACCENT;
        } else if (!failure.isEmpty()) {
            state = "Not connected";
        } else {
            state = "Connecting…";
            color = Ui.STOPPED;
        }
        if (!fresh() && lastStatus != null) state += ", showing status from " + time(lastStatus.optDouble("at", 0));
        header.addView(ui.state(ui.text(state, 14, Ui.MUTED), color));
    }

    private void drawNotices() {
        if (!fresh() && !failure.isEmpty()) {
            LinearLayout box = ui.card();
            box.addView(ui.title("No connection to the host", 16));
            ui.add(box, ui.text(failure, 14, Ui.MUTED), 4);
            ui.share(box, 12,
                    ui.button("Try again", Ui.Kind.PRIMARY, this::refresh),
                    ui.button("Check connection", Ui.Kind.NORMAL, () -> show(CONNECTION)));
            ui.add(content, box, 8);
        }
        long days = daysLeft();
        if (days <= 14) {
            LinearLayout box = ui.card();
            box.addView(ui.title(days < 0 ? "Access has expired" : "Access expires " + (days == 0 ? "today" : "in " + days + (days == 1 ? " day" : " days")), 16));
            ui.add(box, ui.text("Create a new pairing code under Android access in ServerLab and pair this phone again.", 14, Ui.MUTED), 4);
            ui.add(box, ui.button("Pair again", Ui.Kind.NORMAL, this::pairScreen), 12);
            ui.add(content, box, 8);
        }
    }

    private long daysLeft() {
        double expires = connection.optDouble("expires", 0);
        if (expires <= 0) return Long.MAX_VALUE;
        return (long) Math.floor((expires - System.currentTimeMillis() / 1000.0) / 86400);
    }

    // Servers

    private void drawServers() {
        drawNotices();
        JSONArray servers = lastStatus == null ? null : lastStatus.optJSONArray("servers");
        if (servers != null && servers.length() > 4) {
            EditText search = ui.input("Search servers");
            search.setSingleLine(true);
            search.setText(filter);
            search.addTextChangedListener(new TextWatcher() {
                @Override
                public void beforeTextChanged(CharSequence text, int start, int count, int after) {}

                @Override
                public void onTextChanged(CharSequence text, int start, int before, int count) {
                    filter = text.toString().toLowerCase(Locale.ROOT).trim();
                    drawCards();
                }

                @Override
                public void afterTextChanged(Editable text) {}
            });
            ui.add(content, search, 8);
        }
        cards = ui.add(content, ui.column(), 0);
        drawCards();
    }

    private void drawCards() {
        cards.removeAllViews();
        JSONArray servers = lastStatus == null ? null : lastStatus.optJSONArray("servers");
        if (servers == null) {
            if (failure.isEmpty()) ui.add(cards, ui.text("Getting server status…", 15, Ui.MUTED), 16);
            return;
        }
        if (servers.length() == 0) {
            ui.add(cards, ui.text("This phone has no servers. Pair it again in ServerLab and choose which servers it may see.", 15, Ui.MUTED), 16);
            return;
        }
        int shown = 0;
        for (int i = 0; i < servers.length(); i++) {
            JSONObject server = servers.optJSONObject(i);
            if (server == null || !server.optString("name").toLowerCase(Locale.ROOT).contains(filter)) continue;
            ui.add(cards, serverCard(server), shown++ == 0 ? 8 : 12);
        }
        if (shown == 0) ui.add(cards, ui.text("No servers match the search.", 15, Ui.MUTED), 16);
        JSONObject host = lastStatus.optJSONObject("host_cpu");
        JSONArray loads = host == null ? null : host.optJSONArray("cores");
        if (loads != null && loads.length() > 0) {
            LinearLayout card = ui.card();
            card.addView(ui.title("CPU cores on the PC", 18));
            ui.add(card, ui.text((fresh() ? "Everything on it uses " : "At last contact, everything on it used ")
                    + Math.round(host.optDouble("total", 0)) + " % of all cores.", 14, Ui.MUTED), 4);
            ui.add(card, ui.cores(loads), 12);
            ui.add(cards, card, 12);
        }
    }

    /** The server's own CPU use in words, or nothing from an older ServerLab on the PC. */
    private static String cpuUse(JSONObject server, int cores) {
        String text = "";
        if (!server.isNull("cpu_share")) text = "Uses " + Math.round(server.optDouble("cpu_share")) + " % of the whole PC. ";
        if (!server.isNull("cpu_busiest_thread")) {
            int busiest = server.optInt("cpu_busiest_thread");
            text += "Its busiest thread fills " + busiest + " % of one core. ";
        }
        JSONArray allowed = server.optJSONArray("cpu_allowed");
        if (allowed != null && allowed.length() > 0 && allowed.length() < cores) {
            StringBuilder list = new StringBuilder();
            for (int i = 0; i < allowed.length(); i++) list.append(i == 0 ? "" : ", ").append(allowed.optInt(i));
            text += "It may only use CPU " + list + ".";
        }
        return text.trim();
    }

    private LinearLayout serverCard(JSONObject server) {
        String id = server.optString("id");
        String name = server.optString("name");
        boolean running = server.optBoolean("running");
        boolean working = server.optBoolean("busy");
        boolean live = fresh();
        double restart = server.optDouble("restart_at", 0);
        LinearLayout card = ui.card();
        card.addView(ui.title(name, 18));
        String state = working ? "Job in progress" : running ? "Running for " + duration(server.optLong("uptime")) : "Stopped";
        int color = working ? Ui.WARNING : running ? Ui.ACCENT : Ui.STOPPED;
        if (!live) {
            // Without contact the phone only knows how the server was, not how it is.
            state = running ? "Was running at last contact" : "Was stopped at last contact";
            color = Ui.STOPPED;
        }
        ui.add(card, ui.state(ui.text(state, 14, Ui.MUTED), color), 4);
        if (running && restart > 0) ui.add(card, ui.text(upcoming(server) + time(restart), 14, Ui.MUTED), 4);
        if (!server.optString("warning").isEmpty()) ui.add(card, ui.text(server.optString("warning"), 14, Ui.WARNING), 6);
        if (running) {
            String players = number(server, "players", "");
            if (players != null && server.optInt("max_players") > 0) players += " / " + server.optInt("max_players");
            String memory = server.isNull("ram") ? null : String.format(Locale.ROOT, "%.1f GB", server.optDouble("ram") / 1024);
            ui.share(card, 12, ui.metric("Players", players), ui.metric("Server FPS", number(server, "fps", "")));
            ui.share(card, 8, ui.metric("Memory", memory), ui.metric("CPU (100 % is one core)", number(server, "cpu", " %")));
            JSONObject host = lastStatus.optJSONObject("host_cpu");
            JSONArray loads = host == null ? null : host.optJSONArray("cores");
            String use = cpuUse(server, loads == null ? 0 : loads.length());
            if (!use.isEmpty()) ui.add(card, ui.text(use, 14, Ui.MUTED), 8);
        }
        JSONArray scopes = lastStatus.optJSONArray("scopes");
        boolean control = contains(scopes, "control");
        if (control && !running) {
            Button start = ui.button("Start server", Ui.Kind.PRIMARY, () -> confirm(server, "start"));
            ui.enable(start, live && !working);
            ui.add(card, start, 12);
        } else if (control) {
            Button again = ui.button("Restart…", Ui.Kind.NORMAL, () -> confirm(server, "restart"));
            Button stop = ui.button("Stop…", Ui.Kind.DANGER, () -> confirm(server, "stop"));
            ui.enable(again, live && !working);
            ui.enable(stop, live && !working);
            ui.share(card, 12, again, stop);
            if (server.optBoolean("countdown", restart > 0)) {
                Button cancel = ui.button("Cancel countdown", Ui.Kind.NORMAL, () -> confirm(server, "cancel_restart"));
                ui.enable(cancel, live);
                ui.add(card, cancel, 8);
            }
        }
        LinearLayout links = ui.row();
        if (running && contains(scopes, "message")) {
            Button message = ui.button("Message players", Ui.Kind.LINK, () -> message(id, name));
            ui.enable(message, live);
            links.addView(message);
        }
        Button history = ui.button("Last hour", Ui.Kind.LINK, () -> analytics(id, name));
        ui.enable(history, live);
        links.addView(history);
        LinearLayout.LayoutParams edge = new LinearLayout.LayoutParams(-1, -2);
        edge.setMargins(ui.dp(-14), ui.dp(4), 0, ui.dp(-8)); // line the link text up with the card
        card.addView(links, edge);
        if (!control) ui.add(card, ui.text("This phone can view this server, but not start or stop it.", 13, Ui.MUTED), 2);
        return card;
    }

    /** Older versions of ServerLab on the PC do not say which of the two is planned. */
    private static String upcoming(JSONObject server) {
        String action = server.optString("next_action");
        return action.equals("stop") ? "Stops " : action.equals("restart") ? "Restarts " : "Next planned stop or restart ";
    }

    private void confirm(JSONObject status, String action) {
        String server = status.optString("id");
        String name = status.optString("name");
        boolean countdown = action.equals("restart") || action.equals("stop");
        boolean replaces = countdown && status.optBoolean("countdown") && status.has("next_action");
        double planned = status.optDouble("restart_at", 0);
        String verb = action.equals("start") ? "Start" : action.equals("restart") ? "Restart" : action.equals("stop") ? "Stop" : "Cancel countdown";
        LinearLayout body = dialogBody();
        EditText minutes = ui.input("Minutes");
        if (countdown) {
            body.addView(ui.text("Players get a warning first. This needs a working RCon connection on the server.", 15, Ui.MUTED));
            if (replaces) ui.add(body, ui.text("A countdown is running: " + upcoming(status).toLowerCase(Locale.ROOT) + time(planned) + ". This replaces it.", 15, Ui.WARNING), 10);
            ui.add(body, ui.text("Minutes until the server " + (action.equals("stop") ? "stops" : "restarts") + " (1–60)", 14, Ui.TEXT), 14);
            minutes.setInputType(InputType.TYPE_CLASS_NUMBER);
            minutes.setFilters(new InputFilter[] {new InputFilter.LengthFilter(2)});
            minutes.setText("10");
            ui.add(body, minutes, 6);
        } else {
            body.addView(ui.text(action.equals("start")
                    ? "The server starts with its current settings and mods."
                    : "The planned stop or restart is called off.", 15, Ui.MUTED));
        }
        dialog((action.equals("cancel_restart") ? "Cancel the countdown for " : verb + " ") + name + "?")
                .setView(body)
                .setPositiveButton(verb, (d, w) -> guard(() -> {
                    JSONObject command = new JSONObject().put("method", "action").put("server", server).put("action", action);
                    if (countdown) {
                        String typed = minutes.getText().toString();
                        int value = typed.isEmpty() ? 0 : Integer.parseInt(typed);
                        if (value < 1 || value > 60) throw new Exception("Choose a countdown from 1 to 60 minutes.");
                        command.put("minutes", value);
                        if (replaces) command.put("replaces", planned);
                    }
                    send(command);
                }))
                .setNegativeButton("Back", null)
                .show();
    }

    private void message(String server, String name) {
        LinearLayout body = dialogBody();
        EditText field = ui.input("Message to all players");
        field.setFilters(new InputFilter[] {new InputFilter.LengthFilter(240)});
        field.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_CAP_SENTENCES);
        body.addView(field);
        dialog("Message to " + name)
                .setView(body)
                .setPositiveButton("Send", (d, w) -> guard(() -> {
                    String text = field.getText().toString().trim();
                    if (text.isEmpty()) throw new Exception("Write a message first.");
                    send(new JSONObject().put("method", "action").put("server", server).put("action", "say").put("message", text));
                }))
                .setNegativeButton("Back", null)
                .show();
    }

    private void analytics(String server, String name) {
        if (connection == null || busy) return;
        JSONObject selected = connection;
        busy = true;
        network.execute(() -> {
            try {
                JSONObject result = Api.call(selected, "/v1/request", new JSONObject().put("method", "analytics").put("server", server), false);
                post(() -> {
                    busy = false;
                    JSONArray rows = result.optJSONArray("history");
                    LinearLayout body = dialogBody();
                    String[][] charts = {{"Server FPS", "engine", ""}, {"CPU (100 % is one core)", "cpu", " %"}, {"Memory", "ram", " MB"}};
                    for (String[] chart : charts) {
                        LinearLayout.LayoutParams size = new LinearLayout.LayoutParams(-1, ui.dp(150));
                        size.bottomMargin = ui.dp(12);
                        body.addView(new Ui.Trend(this, ui, chart[0], chart[1], chart[2], rows), size);
                    }
                    ScrollView view = new ScrollView(this);
                    view.addView(body);
                    dialog(name + ", last hour").setView(view).setPositiveButton("Close", null).show();
                });
            } catch (Exception error) {
                post(() -> {
                    busy = false;
                    error(error);
                });
            }
        });
    }

    // Activity

    private void drawActivity() {
        drawNotices();
        JSONArray jobs = lastStatus == null ? null : lastStatus.optJSONArray("jobs");
        if (jobs == null || jobs.length() == 0) {
            ui.add(content, ui.title("Nothing sent yet", 17), 16);
            ui.add(content, ui.text("Commands you send from this phone appear here with their result.", 15, Ui.MUTED), 4);
            return;
        }
        ui.add(content, ui.text("Commands sent from this phone", 14, Ui.MUTED), 8);
        for (int i = 0; i < jobs.length(); i++) {
            JSONObject job = jobs.optJSONObject(i);
            if (job == null) continue;
            LinearLayout card = ui.card();
            card.addView(ui.title(actionName(job.optString("action")) + ", " + serverName(job.optString("server")), 16));
            String status = job.optString("status");
            boolean failed = status.equals("failed");
            boolean done = status.equals("completed");
            int color = failed ? Ui.DANGER : done ? Ui.ACCENT : Ui.WARNING;
            ui.add(card, ui.state(ui.text(sentence(status) + ", " + time(job.optDouble("created")), 14, Ui.MUTED), color), 4);
            String result = job.optString("result");
            if (!result.isEmpty() && !result.equals("null")) {
                TextView text = ui.add(card, ui.text(result, 14, failed ? Ui.DANGER : Ui.MUTED), 6);
                text.setTextIsSelectable(true);
            }
            ui.add(content, card, 10);
        }
    }

    private String serverName(String id) {
        JSONArray servers = lastStatus.optJSONArray("servers");
        for (int i = 0; servers != null && i < servers.length(); i++) {
            JSONObject server = servers.optJSONObject(i);
            if (server != null && server.optString("id").equals(id)) return server.optString("name");
        }
        return "unknown server";
    }

    private static String actionName(String action) {
        switch (action) {
            case "cancel_restart": return "Cancel countdown";
            case "say": return "Message";
            default: return sentence(action);
        }
    }

    // Connection

    private void drawConnection() {
        drawNotices();
        LinearLayout card = ui.card();
        fact(card, "Address", connection.optString("url"));
        fact(card, "Last answer", lastContact == 0 ? "None since the app opened" : time(lastContact / 1000.0) + " (" + latency + " ms)");
        if (lastStatus != null) {
            fact(card, "Background agent", lastStatus.optString("version") + ", build " + lastStatus.optInt("build"));
            JSONArray scopes = lastStatus.optJSONArray("scopes");
            fact(card, "This phone may", "View status"
                    + (contains(scopes, "control") ? ", start and stop servers" : "")
                    + (contains(scopes, "message") ? ", message players" : ""));
        }
        if (connection.optDouble("expires", 0) > 0) fact(card, "Access expires", DateFormat.getMediumDateFormat(this).format(new Date((long) (connection.optDouble("expires") * 1000))));
        fact(card, "Certificate SHA-256", grouped(connection.optString("fingerprint")));
        ui.add(content, card, 8);

        LinearLayout alerts = ui.card();
        Switch toggle = new Switch(this);
        toggle.setText("Alerts in the background");
        toggle.setTextColor(Ui.TEXT);
        toggle.setTextSize(16);
        toggle.setMinHeight(ui.dp(48));
        boolean[] enabled = {false};
        guard(() -> enabled[0] = Vault.read(this).optBoolean("monitor", false));
        toggle.setChecked(enabled[0]);
        toggle.setOnCheckedChangeListener((view, on) -> guard(() -> monitor(on)));
        ui.add(alerts, toggle, 0);
        ui.add(alerts, ui.text("Checks about every 15 minutes and tells you if a server has stopped or the host cannot be reached. Battery saving can delay it, so it is not instant.", 14, Ui.MUTED), 2);
        ui.add(content, alerts, 12);

        if (!fresh() && !failure.isEmpty()) {
            LinearLayout help = ui.card();
            help.addView(ui.title("What to check", 16));
            ui.add(help, ui.text("The PC is on and the background agent is running. The ServerLab window may be closed.\n\n"
                    + "Android access in ServerLab says it is listening.\n\n"
                    + "Windows Firewall allows the port, and the router forwards it if you use mobile data.\n\n"
                    + "A home network address only works on the same network or through a VPN.", 14, Ui.MUTED), 6);
            ui.add(content, help, 12);
        }
        ui.share(content, 16, ui.button("Rename", Ui.Kind.NORMAL, this::renameHost), ui.button("Pair another host", Ui.Kind.NORMAL, this::pairScreen));
        ui.add(content, ui.button("Forget this host…", Ui.Kind.DANGER, this::forgetHost), 8);
    }

    private void fact(LinearLayout card, String name, String value) {
        boolean first = card.getChildCount() == 0;
        ui.add(card, ui.text(name, 13, Ui.MUTED), first ? 0 : 12);
        TextView text = ui.add(card, ui.text(value, 15, Ui.TEXT), 2);
        text.setTextIsSelectable(true);
    }

    private void monitor(boolean on) throws Exception {
        synchronized (Vault.class) {
            JSONObject vault = Vault.read(this);
            vault.put("monitor", on);
            Vault.write(this, vault);
        }
        MonitorWorker.schedule(this);
        if (!on) return;
        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[] {Manifest.permission.POST_NOTIFICATIONS}, 44);
        }
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] permissions, int[] results) {
        if (code == 44 && (results.length == 0 || results[0] != PackageManager.PERMISSION_GRANTED)) {
            dialog("Notifications are blocked")
                    .setMessage("Alerts cannot be shown until you allow notifications for ServerLab in Android settings.")
                    .setPositiveButton("OK", null)
                    .show();
        }
    }

    // Hosts

    private int connectionCount() {
        try {
            return Vault.read(this).getJSONArray("connections").length();
        } catch (Exception error) {
            return 0;
        }
    }

    private boolean hasConnections() {
        return connectionCount() > 0;
    }

    private void hosts() {
        guard(() -> {
            JSONArray all = Vault.read(this).getJSONArray("connections");
            String[] names = new String[all.length()];
            for (int i = 0; i < names.length; i++) names[i] = all.getJSONObject(i).optString("name", "Host");
            dialog("Choose host")
                    .setItems(names, (d, index) -> guard(() -> {
                        synchronized (Vault.class) {
                            JSONObject vault = Vault.read(this);
                            vault.put("active", index);
                            Vault.write(this, vault);
                        }
                        home();
                    }))
                    .setNegativeButton("Back", null)
                    .show();
        });
    }

    private void renameHost() {
        JSONObject selected = connection;
        LinearLayout body = dialogBody();
        EditText name = ui.input("Host name");
        name.setSingleLine(true);
        name.setFilters(new InputFilter[] {new InputFilter.LengthFilter(60)});
        name.setText(selected.optString("name"));
        body.addView(name);
        dialog("Rename host")
                .setView(body)
                .setPositiveButton("Save", (d, w) -> guard(() -> {
                    String value = name.getText().toString().trim();
                    if (value.isEmpty()) throw new Exception("Write a name first.");
                    synchronized (Vault.class) {
                        JSONObject vault = Vault.read(this);
                        JSONArray all = vault.getJSONArray("connections");
                        for (int i = 0; i < all.length(); i++) {
                            if (all.getJSONObject(i).getString("token").equals(selected.getString("token"))) all.getJSONObject(i).put("name", value);
                        }
                        Vault.write(this, vault);
                    }
                    selected.put("name", value);
                    draw();
                }))
                .setNegativeButton("Back", null)
                .show();
    }

    private void forgetHost() {
        JSONObject selected = connection;
        dialog("Forget " + selected.optString("name", "this host") + "?")
                .setMessage("The phone loses its access key and has to be paired again. Also remove the phone under Android access in ServerLab.")
                .setPositiveButton("Forget", (d, w) -> guard(() -> {
                    synchronized (Vault.class) {
                        JSONObject vault = Vault.read(this);
                        JSONArray all = vault.getJSONArray("connections");
                        for (int i = all.length() - 1; i >= 0; i--) {
                            if (all.getJSONObject(i).getString("token").equals(selected.getString("token"))) all.remove(i);
                        }
                        vault.put("active", 0);
                        Vault.write(this, vault);
                    }
                    home();
                }))
                .setNegativeButton("Back", null)
                .show();
    }

    // Pairing

    private void pairScreen() {
        connection = null;
        lastStatus = null;
        connected = false;
        fetching = false;
        frame();
        header.addView(ui.title("Connect to ServerLab", 22));
        ui.add(content, ui.text("On your Windows PC, open Android access in ServerLab. Turn access on, choose what this phone may do, and create a pairing code.", 15, Ui.MUTED), 4);
        LinearLayout card = ui.card();
        card.addView(ui.text("Name of this phone", 14, Ui.MUTED));
        EditText name = ui.input("Phone name");
        name.setSingleLine(true);
        name.setFilters(new InputFilter[] {new InputFilter.LengthFilter(60)});
        name.setText(Build.MODEL);
        ui.add(card, name, 6);
        ui.add(card, ui.button("Scan pairing code", Ui.Kind.PRIMARY, () -> new IntentIntegrator(this)
                .setDesiredBarcodeFormats(Collections.singletonList("QR_CODE"))
                .setPrompt("Scan the code shown in ServerLab")
                .setBeepEnabled(false)
                .initiateScan()), 14);
        ui.add(content, card, 16);

        LinearLayout manual = ui.card();
        manual.addView(ui.title("No camera?", 16));
        ui.add(manual, ui.text("Paste the pairing text from ServerLab instead.", 14, Ui.MUTED), 4);
        invitation = ui.input("Pairing text");
        invitation.setMaxLines(5);
        invitation.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_MULTI_LINE | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        ui.add(manual, invitation, 10);
        ui.add(manual, ui.button("Continue", Ui.Kind.NORMAL, () -> review(name.getText().toString().trim())), 10);
        ui.add(content, manual, 12);
        ui.add(content, ui.text("A pairing code works once and expires after five minutes.", 14, Ui.MUTED), 14);
        if (hasConnections()) ui.add(content, ui.button("Back", Ui.Kind.LINK, this::home), 8);
        phoneName = name;
    }

    private EditText phoneName;

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        IntentResult result = IntentIntegrator.parseActivityResult(requestCode, resultCode, data);
        if (result == null) {
            super.onActivityResult(requestCode, resultCode, data);
        } else if (result.getContents() != null && invitation != null) {
            invitation.setText(result.getContents());
            review(phoneName.getText().toString().trim());
        }
    }

    private void review(String name) {
        JSONObject setup;
        String url;
        String pin;
        try {
            setup = new JSONObject(invitation.getText().toString());
            url = setup.getString("url");
            pin = setup.getString("fingerprint");
            setup.getString("code");
        } catch (JSONException error) {
            error(new Exception("This is not a ServerLab pairing code. Create a new one under Android access."));
            return;
        }
        if (setup.optInt("protocol") != 1) {
            error(new Exception("This pairing code is from a different version. Update ServerLab and this app."));
            return;
        }
        if (name.isEmpty()) {
            error(new Exception("Give this phone a name first."));
            return;
        }
        dialog("Is this your PC?")
                .setMessage("Compare the certificate with the one under Android access in ServerLab. Pair only if they match.\n\n" + url + "\n\n" + grouped(pin))
                .setPositiveButton("They match, pair", (d, w) -> pair(setup, url, pin, name))
                .setNegativeButton("Back", null)
                .show();
    }

    private void pair(JSONObject setup, String url, String pin, String name) {
        if (busy) return;
        busy = true;
        Toast.makeText(this, "Pairing…", Toast.LENGTH_SHORT).show();
        network.execute(() -> {
            try {
                JSONObject body = new JSONObject().put("code", setup.getString("code")).put("name", name);
                JSONObject result = Api.call(setup, "/v1/pair", body, true);
                JSONObject item = new JSONObject()
                        .put("url", url)
                        .put("fingerprint", pin)
                        .put("token", result.getString("token"))
                        .put("name", java.net.URI.create(url).getHost())
                        .put("expires", result.getDouble("expires"));
                synchronized (Vault.class) {
                    JSONObject vault = Vault.read(this);
                    JSONArray list = vault.getJSONArray("connections");
                    int index = list.length();
                    // Pairing the same PC again replaces the old access instead of adding a duplicate host.
                    for (int i = 0; i < list.length(); i++) {
                        JSONObject old = list.getJSONObject(i);
                        if (old.getString("url").equals(url) && old.getString("fingerprint").equalsIgnoreCase(pin)) {
                            index = i;
                            item.put("name", old.optString("name"));
                        }
                    }
                    list.put(index, item);
                    vault.put("active", index);
                    Vault.write(this, vault);
                }
                post(() -> {
                    busy = false;
                    home();
                });
            } catch (Exception error) {
                post(() -> {
                    busy = false;
                    error(new Exception(diagnose(error)));
                });
            }
        });
    }

    // Network

    private void refresh() {
        if (connection == null || busy) return;
        JSONObject selected = connection;
        busy = true;
        fetching = true;
        long began = SystemClock.elapsedRealtime();
        network.execute(() -> {
            try {
                JSONObject result = Api.call(selected, "/v1/request", new JSONObject().put("method", "status"), false);
                Vault.cache(this, selected, result);
                post(() -> {
                    busy = false;
                    if (connection != selected) return;
                    fetching = false;
                    connected = true;
                    failure = "";
                    lastContact = System.currentTimeMillis();
                    lastContactElapsed = SystemClock.elapsedRealtime();
                    latency = lastContactElapsed - began;
                    serverTime = result.optDouble("at", 0);
                    lastStatus = result;
                    draw();
                });
            } catch (Exception error) {
                post(() -> {
                    busy = false;
                    if (connection != selected) return;
                    fetching = false;
                    connected = false;
                    failure = diagnose(error);
                    draw();
                });
            }
        });
    }

    private void send(JSONObject body) throws Exception {
        if (connection == null) return;
        if (busy) throw new Exception("The app is still waiting for an answer. Try again in a moment.");
        if (!fresh() || serverTime <= 0) throw new Exception("The status is too old to act on. Refresh and try again.");
        JSONObject selected = connection;
        double now = serverTime + (SystemClock.elapsedRealtime() - lastContactElapsed) / 1000.0;
        body.put("request", UUID.randomUUID().toString().replace("-", "")).put("expires", now + 60);
        busy = true;
        Toast.makeText(this, "Sending…", Toast.LENGTH_SHORT).show();
        network.execute(() -> {
            try {
                Api.call(selected, "/v1/request", body, false);
                post(() -> {
                    busy = false;
                    if (connection != selected) return;
                    Toast.makeText(this, "Received by the host. See Activity for the result.", Toast.LENGTH_LONG).show();
                    handler.postDelayed(this::refresh, 1200);
                });
            } catch (Exception error) {
                // The host may have accepted it before the connection failed, so never retry by itself.
                post(() -> {
                    busy = false;
                    dialog("No confirmation from the host")
                            .setMessage(diagnose(error) + "\n\nThe command may still have been received. Check Activity before you send it again.")
                            .setPositiveButton("Open Activity", (d, w) -> {
                                if (connection == null) return;
                                show(ACTIVITY);
                                refresh();
                            })
                            .setNegativeButton("Close", null)
                            .show();
                });
            }
        });
    }

    private static String diagnose(Exception error) {
        String raw = error.getMessage() == null ? "The request could not be completed." : error.getMessage();
        String low = raw.toLowerCase(Locale.ROOT);
        if (error instanceof java.net.UnknownHostException) return "The address was not found. Check the host name and the phone's internet connection.";
        if (error instanceof javax.net.ssl.SSLException || low.contains("certificate") || low.contains("fingerprint")) {
            return "The certificate does not match the one this phone was paired with. If you replaced it on the PC, create a new pairing code.";
        }
        if (error instanceof java.net.SocketTimeoutException) return "The host did not answer in time. Check that the PC is on and the port is open.";
        if (error instanceof java.net.ConnectException) return "The host refused the connection. Check that Android access is listening in ServerLab.";
        if (low.contains("revoked") || low.contains("expired or") || low.contains("access denied")) return "This phone's access has expired or was removed. Pair it again in ServerLab.";
        return raw;
    }

    // Formatting

    private static boolean contains(JSONArray list, String key) {
        for (int i = 0; list != null && i < list.length(); i++) if (key.equals(list.optString(i))) return true;
        return false;
    }

    private static String number(JSONObject from, String key, String unit) {
        return from.isNull(key) ? null : Math.round(from.optDouble(key)) + unit;
    }

    private static String duration(long seconds) {
        long minutes = seconds / 60;
        long hours = minutes / 60;
        if (hours >= 24) return hours / 24 + " d " + hours % 24 + " h";
        return hours > 0 ? hours + " h " + minutes % 60 + " min" : minutes + " min";
    }

    private String time(double seconds) {
        Date date = new Date((long) (seconds * 1000));
        String clock = DateFormat.getTimeFormat(this).format(date);
        return android.text.format.DateUtils.isToday(date.getTime()) ? clock : DateFormat.format("d MMM", date) + " " + clock;
    }

    private static String sentence(String value) {
        return value.isEmpty() ? value : value.substring(0, 1).toUpperCase(Locale.ROOT) + value.substring(1).replace('_', ' ');
    }

    private static String grouped(String pin) {
        return pin.replaceAll("(.{4})(?=.)", "$1 ");
    }
}
