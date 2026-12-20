package com.cruzdoodelz.serverstudio;

import android.content.Context;
import android.content.res.ColorStateList;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.Typeface;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;
import org.json.JSONArray;
import org.json.JSONObject;

/** Shared colours and widgets. The colours match theme.py in the Windows application. */
final class Ui {
    static final int BACKGROUND = Color.parseColor("#0f1317");
    static final int SURFACE = Color.parseColor("#171d23");
    static final int RAISED = Color.parseColor("#202830");
    static final int FIELD = Color.parseColor("#11161b");
    static final int BORDER = Color.parseColor("#29323b");
    static final int BORDER_STRONG = Color.parseColor("#3a4651");
    static final int TEXT = Color.parseColor("#e6eaed");
    static final int MUTED = Color.parseColor("#98a4ae");
    static final int ACCENT = Color.parseColor("#5fd6b8");
    static final int ON_ACCENT = Color.parseColor("#08231d");
    static final int DANGER = Color.parseColor("#f09a93");
    static final int WARNING = Color.parseColor("#e9b863");
    static final int STOPPED = Color.parseColor("#7c8993");

    enum Kind { PRIMARY, NORMAL, DANGER, LINK }

    private final Context context;

    Ui(Context context) {
        this.context = context;
    }

    int dp(int value) {
        return Math.round(value * context.getResources().getDisplayMetrics().density);
    }

    LinearLayout column() {
        LinearLayout layout = new LinearLayout(context);
        layout.setOrientation(LinearLayout.VERTICAL);
        return layout;
    }

    LinearLayout row() {
        LinearLayout layout = new LinearLayout(context);
        layout.setGravity(Gravity.CENTER_VERTICAL);
        return layout;
    }

    TextView text(String value, int size, int color) {
        TextView view = new TextView(context);
        view.setText(value);
        view.setTextSize(size);
        view.setTextColor(color);
        return view;
    }

    TextView title(String value, int size) {
        TextView view = text(value, size, TEXT);
        view.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        return view;
    }

    GradientDrawable shape(int fill, int stroke, int radius) {
        GradientDrawable drawable = new GradientDrawable();
        drawable.setColor(fill);
        drawable.setCornerRadius(dp(radius));
        drawable.setStroke(dp(1), stroke);
        return drawable;
    }

    LinearLayout card() {
        LinearLayout box = column();
        box.setPadding(dp(16), dp(14), dp(16), dp(14));
        box.setBackground(shape(SURFACE, BORDER, 12));
        return box;
    }

    Button button(String title, Kind kind, Runnable action) {
        Button view = new Button(context);
        view.setText(title);
        view.setAllCaps(false);
        view.setTextSize(14);
        view.setStateListAnimator(null);
        view.setMinHeight(dp(48));
        view.setMinimumHeight(dp(48));
        view.setMinWidth(0);
        view.setMinimumWidth(0);
        view.setPadding(dp(14), 0, dp(14), 0);
        int fill = kind == Kind.PRIMARY ? ACCENT : kind == Kind.NORMAL ? RAISED : Color.TRANSPARENT;
        int stroke = kind == Kind.PRIMARY ? ACCENT : kind == Kind.NORMAL ? BORDER_STRONG
                : kind == Kind.DANGER ? Color.parseColor("#5d3b3b") : Color.TRANSPARENT;
        int color = kind == Kind.PRIMARY ? ON_ACCENT : kind == Kind.DANGER ? DANGER : kind == Kind.LINK ? ACCENT : TEXT;
        view.setTextColor(color);
        view.setBackground(new RippleDrawable(
                ColorStateList.valueOf(Color.argb(50, 255, 255, 255)), shape(fill, stroke, 8), shape(Color.WHITE, Color.WHITE, 8)));
        view.setOnClickListener(v -> action.run());
        return view;
    }

    void enable(Button view, boolean enabled) {
        view.setEnabled(enabled);
        view.setAlpha(enabled ? 1f : 0.45f);
    }

    EditText input(String hint) {
        EditText field = new EditText(context);
        field.setTextColor(TEXT);
        field.setHintTextColor(MUTED);
        field.setHint(hint);
        field.setTextSize(16);
        field.setMinHeight(dp(48));
        field.setPadding(dp(12), dp(10), dp(12), dp(10));
        field.setBackground(shape(FIELD, BORDER_STRONG, 8));
        return field;
    }

    /** Adds a full-width child with space above it. */
    <V extends View> V add(LinearLayout parent, V view, int top) {
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-1, -2);
        params.topMargin = dp(top);
        parent.addView(view, params);
        return view;
    }

    /** Adds equally wide children to one row. */
    void share(LinearLayout parent, int top, View... views) {
        LinearLayout line = new LinearLayout(context);
        for (int i = 0; i < views.length; i++) {
            LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(0, -1, 1);
            if (i > 0) params.leftMargin = dp(8);
            line.addView(views[i], params);
        }
        add(parent, line, top);
    }

    /** A coloured dot followed by text. The text always says what the colour means. */
    LinearLayout state(TextView label, int color) {
        LinearLayout line = row();
        View dot = new View(context);
        GradientDrawable circle = new GradientDrawable();
        circle.setShape(GradientDrawable.OVAL);
        circle.setColor(color);
        dot.setBackground(circle);
        LinearLayout.LayoutParams size = new LinearLayout.LayoutParams(dp(9), dp(9));
        size.rightMargin = dp(8);
        line.addView(dot, size);
        line.addView(label, new LinearLayout.LayoutParams(0, -2, 1));
        return line;
    }

    LinearLayout metric(String name, String value) {
        LinearLayout tile = column();
        tile.setPadding(dp(12), dp(8), dp(12), dp(8));
        tile.setBackground(shape(FIELD, BORDER, 8));
        tile.addView(text(name, 12, MUTED));
        tile.addView(value == null ? text("No data", 16, STOPPED) : title(value, 19));
        return tile;
    }

    /** One bar per logical CPU, with the number below. */
    View cores(JSONArray loads) {
        StringBuilder spoken = new StringBuilder("Load per CPU.");
        for (int i = 0; i < loads.length(); i++) spoken.append(" CPU ").append(i).append(": ").append(loads.optInt(i)).append(" percent.");
        Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
        View view = new View(context) {
            @Override
            protected void onDraw(Canvas canvas) {
                int count = loads.length();
                int perRow = Math.min(count, 16);
                int rows = (count + perRow - 1) / perRow;
                float gap = dp(4), width = (getWidth() - gap * (perRow - 1)) / perRow, row = getHeight() / (float) rows;
                paint.setTextAlign(Paint.Align.CENTER);
                paint.setTextSize(dp(10));
                for (int i = 0; i < count; i++) {
                    float left = i % perRow * (width + gap), top = i / perRow * row, bottom = top + row - dp(16);
                    int load = Math.min(100, loads.optInt(i));
                    paint.setColor(FIELD);
                    canvas.drawRoundRect(left, top, left + width, bottom, dp(3), dp(3), paint);
                    paint.setColor(load >= 90 ? WARNING : ACCENT);
                    canvas.drawRoundRect(left, bottom - (bottom - top) * load / 100f, left + width, bottom, dp(3), dp(3), paint);
                    paint.setColor(MUTED);
                    canvas.drawText(Integer.toString(i), left + width / 2, bottom + dp(12), paint);
                }
            }
        };
        view.setContentDescription(spoken);
        view.setMinimumHeight(dp(72 * ((loads.length() + 15) / 16)));
        return view;
    }

    TextView tab(String name, int icon, Runnable action) {
        TextView view = text(name, 12, MUTED);
        view.setGravity(Gravity.CENTER);
        view.setPadding(0, dp(8), 0, dp(8));
        view.setMinHeight(dp(56));
        Drawable image = context.getDrawable(icon).mutate();
        image.setBounds(0, 0, dp(22), dp(22));
        view.setCompoundDrawables(null, image, null, null);
        view.setCompoundDrawablePadding(dp(3));
        view.setOnClickListener(v -> action.run());
        return view;
    }

    void selectTab(TextView view, boolean selected) {
        view.setSelected(selected);
        view.setTextColor(selected ? ACCENT : MUTED);
        view.getCompoundDrawables()[1].setTint(selected ? ACCENT : MUTED);
    }

    /** One line per measurement, scaled from zero, with the latest and highest values written out. */
    static final class Trend extends View {
        private final Ui ui;
        private final String name;
        private final String key;
        private final String unit;
        private final JSONArray rows;
        private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);

        Trend(Context context, Ui ui, String name, String key, String unit, JSONArray rows) {
            super(context);
            this.ui = ui;
            this.name = name;
            this.key = key;
            this.unit = unit;
            this.rows = rows == null ? new JSONArray() : rows;
            double[] range = range();
            setContentDescription(name + ". " + (range == null ? "No measurements yet" : caption(range)));
        }

        private double[] range() {
            double max = 0;
            double last = Double.NaN;
            for (int i = 0; i < rows.length(); i++) {
                JSONObject row = rows.optJSONObject(i);
                if (row == null || row.isNull(key)) continue;
                last = row.optDouble(key);
                max = Math.max(max, last);
            }
            return Double.isNaN(last) ? null : new double[] {last, max};
        }

        private String caption(double[] range) {
            return "Now " + Math.round(range[0]) + unit + ", highest " + Math.round(range[1]) + unit;
        }

        private void label(Canvas canvas, String value, int size, int color, int y) {
            paint.setStyle(Paint.Style.FILL);
            paint.setColor(color);
            paint.setTextSize(size * getResources().getDisplayMetrics().scaledDensity);
            canvas.drawText(value, 0, ui.dp(y), paint);
        }

        @Override
        protected void onDraw(Canvas canvas) {
            super.onDraw(canvas);
            label(canvas, name, 14, TEXT, 18);
            double[] range = range();
            label(canvas, range == null ? "No measurements yet" : caption(range), 12, MUTED, 38);
            if (range == null) return;
            float top = ui.dp(52);
            float bottom = getHeight() - ui.dp(14);
            paint.setColor(BORDER);
            paint.setStrokeWidth(ui.dp(1));
            canvas.drawLine(0, bottom, getWidth(), bottom, paint);
            double max = Math.max(1, range[1]);
            Path path = new Path();
            boolean drawing = false;
            for (int i = 0; i < rows.length(); i++) {
                JSONObject row = rows.optJSONObject(i);
                if (row == null || row.isNull(key)) {
                    drawing = false;
                    continue;
                }
                float x = getWidth() * i / (float) Math.max(1, rows.length() - 1);
                float y = bottom - (float) (row.optDouble(key) / max) * (bottom - top);
                if (drawing) path.lineTo(x, y);
                else path.moveTo(x, y);
                drawing = true;
            }
            paint.setStyle(Paint.Style.STROKE);
            paint.setStrokeWidth(ui.dp(2));
            paint.setStrokeJoin(Paint.Join.ROUND);
            paint.setColor(ACCENT);
            canvas.drawPath(path, paint);
        }
    }
}
