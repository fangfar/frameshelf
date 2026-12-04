package cn.xvyan.drawingmobile;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.ContentValues;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.os.Handler;
import android.os.Looper;
import android.provider.MediaStore;
import android.text.Editable;
import android.text.TextWatcher;
import android.util.Log;
import android.util.LruCache;
import android.content.res.Configuration;
import android.text.TextUtils;
import android.view.ViewGroup;
import android.widget.BaseAdapter;
import android.widget.FrameLayout;
import android.widget.GridView;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import android.view.Gravity;
import android.view.View;
import android.widget.ArrayAdapter;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.HorizontalScrollView;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Spinner;
import android.widget.TextView;
import android.widget.Toast;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.file.Files;
import java.nio.file.StandardCopyOption;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Random;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.zip.ZipOutputStream;

public final class MainActivity extends Activity {
    private static final int PICK_PACK = 1, SAVE_ZIP = 2, SAVE_IMAGE = 3;
    private int ink, paper, accent, muted, panel, selected, surface, onAccent;
    private final ThreadPoolExecutor photoWorker = new ThreadPoolExecutor(2, 2, 0, TimeUnit.MILLISECONDS, new LinkedBlockingQueue<>());
    private final LruCache<String, Bitmap> thumbs = new LruCache<String, Bitmap>(12 * 1024 * 1024) {
        @Override protected int sizeOf(String key, Bitmap value) { return value.getByteCount(); }
    };
    private final List<Gallery.Group> visibleGroups = new ArrayList<>();
    private final Runnable applySearch = this::resetGalleryPage;
    private static final String[] MODE_IDS = {"compose", "tryon", "face"};
    private static final String[] SIZE_IDS = {"1024x1536", "1024x1024", "1536x1024"};
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private final Handler foreground = new Handler(Looper.getMainLooper());
    private final Runnable pollDesktop = new Runnable() {
        @Override public void run() {
            if (!busy && getWindow().getDecorView().hasWindowFocus()) refreshDesktopLibrary();
            foreground.postDelayed(this, 4000);
        }
    };
    private final LinkedHashMap<String, Gallery.Item> picks = new LinkedHashMap<>();
    private final Set<String> textOnly = new HashSet<>();
    private final Set<String> originals = new HashSet<>();
    private final Set<String> favorites = new HashSet<>();
    private final Map<String, Set<String>> filters = new LinkedHashMap<>();
    private final Map<String, String> lastRandom = new LinkedHashMap<>();
    private Gallery gallery;
    private LinearLayout galleryArea, emptyResults, tabs, sections;
    private ScrollView controlsPane;
    private HorizontalScrollView sectionScroll;
    private GridView grid;
    private CoverAdapter covers;
    private EditText query;
    private TextView status, resultsCount, review, importButton, filterButton, favoriteButton;
    private String category = "人脸", search = "";
    private boolean favoritesOnly;
    private int reviewMode, reviewSize;
    private Bundle restoredBrowser;
    private String reviewNotes = "";
    private long desktopVersion;
    private boolean busy;
    private File prepared;
    private Uri pendingImport;
    private String pendingImageId;
    private Uri pendingImageDestination;

    @Override public void onCreate(Bundle state) {
        boolean night = (getResources().getConfiguration().uiMode & Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES;
        setTheme(night ? android.R.style.Theme_Material_NoActionBar : android.R.style.Theme_Material_Light_NoActionBar);
        super.onCreate(state);
        paper = night ? 0xff121416 : 0xfff3f4f5;
        panel = night ? 0xff202428 : Color.WHITE;
        ink = night ? 0xfff1f3f5 : 0xff171717;
        muted = night ? 0xffafb6bf : 0xff626870;
        selected = night ? 0xff482b3b : 0xfffce8f2;
        accent = night ? 0xffffadd3 : 0xff983461;
        onAccent = night ? 0xff351527 : Color.WHITE;
        surface = night ? 0xff32383e : 0xffe8eaed;
        getWindow().setStatusBarColor(panel);
        getWindow().setNavigationBarColor(panel);
        getWindow().getDecorView().setSystemUiVisibility(night ? 0 : View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR | View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR);
        favorites.addAll(getPreferences(MODE_PRIVATE).getStringSet("favorites", new HashSet<>()));
        if (state != null) {
            String name = state.getString("prepared");
            if (name != null && name.matches("composition-[0-9]+\\.zip")) prepared = new File(getCacheDir(), name);
            pendingImport = state.getParcelable("pendingImport");
            pendingImageId = state.getString("pendingImageId");
            pendingImageDestination = state.getParcelable("pendingImageDestination");
        } else {
            pendingImport = incomingZip(getIntent());
        }
        restoredBrowser = (Bundle) getLastNonConfigurationInstance();
        if (restoredBrowser != null) {
            category = restoredBrowser.getString("category", category);
            favoritesOnly = restoredBrowser.getBoolean("favoritesOnly");
            reviewMode = restoredBrowser.getInt("mode");
            reviewSize = restoredBrowser.getInt("size");
            reviewNotes = restoredBrowser.getString("notes", "");
            for (String role : Gallery.ROLES) {
                ArrayList<String> labels = restoredBrowser.getStringArrayList(role);
                if (labels != null) filters.put(role, new HashSet<>(labels));
            }
            ArrayList<String> excluded = restoredBrowser.getStringArrayList("textOnly");
            if (excluded != null) textOnly.addAll(excluded);
            originals.addAll(restoredBrowser.getStringArrayList("originals"));
        }
        buildScreen();
        if (restoredBrowser != null) query.setText(restoredBrowser.getString("query", ""));
        busy = true;
        worker.execute(() -> {
            try {
                File desktop = desktopLibrary();
                if (desktop.isFile()) {
                    long stamp = desktop.lastModified();
                    try {
                        Gallery loaded = new Gallery(desktop, true);
                        runOnUiThread(() -> {
                            desktopVersion = stamp;
                            activate(loaded);
                            finishWork();
                        });
                        return;
                    } catch (Exception error) {
                        Log.w("DrawingMobile", "Cannot read synchronized desktop library", error);
                    }
                }
                File file = new File(getFilesDir(), "library.zip");
                Gallery loaded = file.isFile() ? new Gallery(file) : null;
                runOnUiThread(() -> {
                    if (loaded == null) {
                        status.setTag("暂无素材");
                        status.setText((String) status.getTag());
                        renderGallery();
                    } else {
                        activate(loaded);
                    }
                    finishWork();
                });
            } catch (Exception error) { fail("打开素材失败", error); }
        });
    }

    @Override protected void onResume() {
        super.onResume();
        foreground.postDelayed(pollDesktop, 1000);
    }

    @Override protected void onPause() {
        foreground.removeCallbacks(pollDesktop);
        super.onPause();
    }

    @Override protected void onDestroy() {
        foreground.removeCallbacks(applySearch);
        photoWorker.shutdownNow();
        Gallery previous = gallery;
        worker.execute(() -> {
            if (previous != null) try { previous.close(); } catch (IOException ignored) {}
        });
        worker.shutdown();
        super.onDestroy();
    }

    private File desktopLibrary() {
        return new File(getFilesDir(), "desktop-library.zip");
    }

    private void refreshDesktopLibrary() {
        File file = desktopLibrary();
        long stamp = file.lastModified();
        if (stamp == 0 || stamp == desktopVersion) return;
        busy = true;
        worker.execute(() -> {
            try {
                Gallery loaded = new Gallery(file, true);
                runOnUiThread(() -> {
                    if (!getWindow().getDecorView().hasWindowFocus()) {
                        try { loaded.close(); } catch (IOException ignored) {}
                    } else {
                        desktopVersion = stamp;
                        activate(loaded);
                    }
                    finishWork();
                });
            } catch (Exception error) {
                Log.w("DrawingMobile", "Cannot refresh synchronized desktop library", error);
                runOnUiThread(this::finishWork);
            }
        });
    }

    @Override public Object onRetainNonConfigurationInstance() {
        if (restoredBrowser != null && gallery == null) return restoredBrowser;
        Bundle state = new Bundle();
        state.putString("category", category);
        state.putString("query", query.getText().toString());
        state.putBoolean("favoritesOnly", favoritesOnly);
        state.putInt("mode", reviewMode);
        state.putInt("size", reviewSize);
        state.putString("notes", reviewNotes);
        state.putStringArrayList("picks", new ArrayList<>(picks.keySet()));
        state.putStringArrayList("textOnly", new ArrayList<>(textOnly));
        state.putStringArrayList("originals", new ArrayList<>(originals));
        for (Map.Entry<String, Set<String>> filter : filters.entrySet())
            state.putStringArrayList(filter.getKey(), new ArrayList<>(filter.getValue()));
        state.putInt("first", grid.getFirstVisiblePosition());
        return state;
    }

    @Override protected void onSaveInstanceState(Bundle state) {
        super.onSaveInstanceState(state);
        if (prepared != null) state.putString("prepared", prepared.getName());
        state.putParcelable("pendingImport", pendingImport);
        state.putString("pendingImageId", pendingImageId);
        state.putParcelable("pendingImageDestination", pendingImageDestination);
    }

    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        Uri uri = incomingZip(intent);
        if (uri != null) queueImport(uri);
    }

    private Uri incomingZip(Intent intent) {
        if (intent == null) return null;
        Uri uri = null;
        if (Intent.ACTION_VIEW.equals(intent.getAction())) uri = intent.getData();
        if (Intent.ACTION_SEND.equals(intent.getAction())) {
            Object stream = intent.getParcelableExtra(Intent.EXTRA_STREAM);
            if (stream instanceof Uri) uri = (Uri) stream;
        }
        return uri != null && "content".equals(uri.getScheme()) ? uri : null;
    }

    private void buildScreen() {
        LinearLayout root = column();
        root.setBackgroundColor(paper);
        setContentView(root);
        LinearLayout header = column();
        header.setBackgroundColor(panel);
        header.setPadding(dp(16), dp(8), dp(16), dp(4));
        galleryArea = column();
        root.addView(galleryArea, new LinearLayout.LayoutParams(-1, 0, 1));
        controlsPane = new ScrollView(this);
        controlsPane.addView(header);
        galleryArea.addView(controlsPane);
        LinearLayout titleRow = row();
        TextView title = text("素材库", 25, ink);
        title.setTypeface(null, Typeface.BOLD);
        titleRow.addView(title, new LinearLayout.LayoutParams(0, -2, 1));
        importButton = button("导入素材", false, this::pickPack);
        titleRow.setGravity(Gravity.CENTER_VERTICAL);
        titleRow.addView(importButton);
        header.addView(titleRow);
        status = text("正在读取素材…", 13, muted);
        header.addView(status);
        query = new EditText(this);
        query.setTextColor(ink);
        query.setTextSize(16);
        query.setSingleLine(true);
        query.setHint("搜索名称、分类或角度");
        query.setHintTextColor(muted);
        query.setPadding(dp(14), 0, dp(14), 0);
        query.setBackground(round(paper, 12));
        query.addTextChangedListener(new TextWatcher() {
            @Override public void beforeTextChanged(CharSequence s, int start, int count, int after) {}
            @Override public void onTextChanged(CharSequence s, int start, int before, int count) {
                search = s.toString().trim().toLowerCase(Locale.ROOT);
                foreground.removeCallbacks(applySearch);
                foreground.postDelayed(applySearch, 140);
            }
            @Override public void afterTextChanged(Editable e) {}
        });
        LinearLayout.LayoutParams queryParams = new LinearLayout.LayoutParams(-1, dp(44));
        queryParams.topMargin = dp(6);
        header.addView(query, queryParams);
        tabs = row();
        HorizontalScrollView categoryScroll = new HorizontalScrollView(this);
        categoryScroll.setHorizontalScrollBarEnabled(false);
        categoryScroll.addView(tabs);
        header.addView(categoryScroll);
        sections = row();
        sections.setPadding(0, dp(5), 0, 0);
        sectionScroll = new HorizontalScrollView(this);
        sectionScroll.setHorizontalScrollBarEnabled(false);
        sectionScroll.addView(sections);
        header.addView(sectionScroll);
        LinearLayout tools = row();
        tools.setGravity(Gravity.CENTER_VERTICAL);
        resultsCount = text("", 13, muted);
        tools.addView(resultsCount, new LinearLayout.LayoutParams(0, -2, 1));
        filterButton = button("筛选", false, this::showFilters);
        favoriteButton = button("只看收藏", false, () -> {
            favoritesOnly = !favoritesOnly;
            updateFilters();
            resetGalleryPage();
        });
        tools.addView(filterButton);
        LinearLayout.LayoutParams favoriteParams = new LinearLayout.LayoutParams(-2, -2);
        favoriteParams.leftMargin = dp(8);
        tools.addView(favoriteButton, favoriteParams);
        header.addView(tools);
        grid = new GridView(this);
        grid.setNumColumns(GridView.AUTO_FIT);
        grid.setColumnWidth(dp(145));
        grid.setStretchMode(GridView.STRETCH_COLUMN_WIDTH);
        grid.setVerticalSpacing(dp(8));
        grid.setHorizontalSpacing(dp(8));
        grid.setPadding(dp(12), dp(8), dp(12), dp(12));
        grid.setClipToPadding(false);
        covers = new CoverAdapter();
        grid.setAdapter(covers);
        galleryArea.addView(grid);
        emptyResults = column();
        emptyResults.setPadding(dp(20), dp(20), dp(20), dp(12));
        emptyResults.setGravity(Gravity.CENTER);
        emptyResults.setVisibility(View.GONE);
        galleryArea.addView(emptyResults);
        arrangeGallery(getResources().getConfiguration());
        LinearLayout footer = row();
        footer.setGravity(Gravity.CENTER_VERTICAL);
        footer.setPadding(dp(20), dp(10), dp(20), dp(12));
        footer.setBackgroundColor(panel);
        TextView shuffle = button("随机组合", false, this::randomize);
        LinearLayout.LayoutParams shuffleParams = new LinearLayout.LayoutParams(-2, -2);
        shuffleParams.rightMargin = dp(10);
        footer.addView(shuffle, shuffleParams);
        review = button("", true, this::showReview);
        updateReview();
        footer.addView(review, new LinearLayout.LayoutParams(0, -2, 1));
        root.addView(footer);
    }

    @Override public void onConfigurationChanged(Configuration configuration) {
        super.onConfigurationChanged(configuration);
        arrangeGallery(configuration);
    }

    private void arrangeGallery(Configuration configuration) {
        boolean wide = configuration.screenWidthDp >= 540 && configuration.orientation == Configuration.ORIENTATION_LANDSCAPE;
        galleryArea.setOrientation(wide ? LinearLayout.HORIZONTAL : LinearLayout.VERTICAL);
        controlsPane.setLayoutParams(new LinearLayout.LayoutParams(wide ? dp(246) : -1, wide ? -1 : -2));
        grid.setLayoutParams(new LinearLayout.LayoutParams(wide ? 0 : -1, wide ? -1 : 0, 1));
        emptyResults.setLayoutParams(new LinearLayout.LayoutParams(wide ? 0 : -1, wide ? -1 : 0, 1));
    }

    private List<String> rolesPresent() {
        List<String> roles = new ArrayList<>();
        if (gallery != null) {
            for (String role : Gallery.ROLES) {
                if (!gallery.roles.get(role).groups.isEmpty()) roles.add(role);
            }
        }
        if (roles.isEmpty()) roles.add("人脸");
        return roles;
    }

    private int countOf(String role) {
        return gallery == null ? 0 : gallery.roles.get(role).groups.size();
    }

    private void renderTabs() {
        tabs.removeAllViews();
        List<String> roles = rolesPresent();
        if (!roles.contains(category)) category = roles.get(0);
        for (String role : roles) {
            String title = "整图参考".equals(role) ? "姿势" : role;
            TextView tab = button(title + " " + countOf(role), role.equals(category), () -> {
                if (!role.equals(category)) sectionScroll.scrollTo(0, 0);
                category = role;
                renderTabs();
                resetGalleryPage();
            });
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-2, -2);
            lp.setMargins(dp(2), dp(9), dp(2), 0);
            tabs.addView(tab, lp);
        }
        updateFilters();
    }

    private Set<String> activeFilters() {
        return filters.computeIfAbsent(category, key -> new HashSet<>());
    }

    private void updateFilters() {
        int count = activeFilters().size();
        filterButton.setEnabled(gallery != null);
        filterButton.setText(count == 0 ? "筛选" : "筛选 · " + count);
        favoriteButton.setSelected(favoritesOnly);
        favoriteButton.setText(favoritesOnly ? "显示全部" : "只看收藏");
        favoriteButton.setTextColor(favoritesOnly ? onAccent : accent);
        favoriteButton.setBackground(round(favoritesOnly ? accent : surface, 12));
        renderSections();
    }

    private List<String> availableFilters() {
        return gallery == null ? java.util.Collections.emptyList() : gallery.roles.get(category).sections;
    }

    private void renderSections() {
        int scroll = sectionScroll.getScrollX();
        sections.removeAllViews();
        List<String> options = availableFilters();
        boolean hasSections = !options.isEmpty() && !(options.size() == 1 && options.get(0).equals(category));
        sectionScroll.setVisibility(hasSections ? View.VISIBLE : View.GONE);
        if (!hasSections) return;
        Set<String> active = activeFilters();
        addSectionChip("全部", active.isEmpty(), () -> applyFilters(new HashSet<>()));
        for (String option : options) {
            addSectionChip(sectionLabel(option), active.contains(option), () -> {
                Set<String> next = new HashSet<>(activeFilters());
                if (!next.remove(option)) next.add(option);
                applyFilters(next);
            });
        }
        sectionScroll.post(() -> sectionScroll.scrollTo(scroll, 0));
    }

    private String sectionLabel(String option) {
        return option + " · " + gallery.roles.get(category).sectionCounts.get(option);
    }

    private void addSectionChip(String label, boolean active, Runnable action) {
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-2, -2);
        params.rightMargin = dp(6);
        sections.addView(chip(label, active, action), params);
    }

    private void showFilters() {
        List<String> options = availableFilters();
        Set<String> draft = new HashSet<>(activeFilters());
        boolean[] checked = new boolean[options.size()];
        for (int i = 0; i < checked.length; i++) checked[i] = draft.contains(options.get(i));
        String[] labels = new String[options.size()];
        for (int i = 0; i < labels.length; i++) labels[i] = sectionLabel(options.get(i));
        new AlertDialog.Builder(this).setTitle("人脸".equals(category) ? "筛选人物" : "筛选分类")
                .setMultiChoiceItems(labels, checked, (dialog, index, enabled) -> {
                    if (enabled) draft.add(options.get(index));
                    else draft.remove(options.get(index));
                })
                .setNegativeButton("取消", null)
                .setNeutralButton("清空", (dialog, index) -> applyFilters(new HashSet<>()))
                .setPositiveButton("应用", (dialog, index) -> applyFilters(draft)).show();
    }

    private void applyFilters(Set<String> selection) {
        filters.put(category, selection);
        updateFilters();
        resetGalleryPage();
    }

    private void resetGalleryPage() {
        renderGallery();
        grid.setSelection(0);
    }

    private boolean isFavorite(Gallery.Group group) {
        for (Gallery.Item item : group.views) {
            if (favorites.contains(item.id) || !java.util.Collections.disjoint(favorites, item.previousIds)) return true;
        }
        return false;
    }

    private TextView chip(String label, boolean active, Runnable action) {
        TextView view = text(label, 13, active ? onAccent : muted);
        view.setGravity(Gravity.CENTER);
        view.setMinHeight(dp(44));
        view.setPadding(dp(12), dp(4), dp(12), dp(4));
        view.setBackground(round(active ? accent : surface, 10));
        view.setSelected(active);
        view.setFocusable(true);
        view.setOnClickListener(control -> action.run());
        return view;
    }

    private void renderGallery() {
        visibleGroups.clear();
        if (gallery == null || gallery.items.isEmpty()) {
            covers.notifyDataSetChanged();
            resultsCount.setText("0 组素材");
            grid.setVisibility(View.GONE);
            emptyResults.setVisibility(View.VISIBLE);
            emptyResults.removeAllViews();
            String message = desktopVersion == 0 ? "可导入电脑工作台导出的手机素材包。" : "电脑图库暂无素材。";
            emptyResults.addView(text(message, 15, muted));
            return;
        }
        Set<String> selectedFilters = activeFilters();
        for (Gallery.Group group : gallery.roles.get(category).groups) {
            Gallery.Item item = group.cover;
            if (!selectedFilters.isEmpty() && !selectedFilters.contains(item.filterLabel())) continue;
            if (favoritesOnly && !isFavorite(group)) continue;
            if (!search.isEmpty() && group.views.stream().noneMatch(view -> view.searchText.contains(search))) continue;
            visibleGroups.add(group);
        }
        covers.notifyDataSetChanged();
        resultsCount.setText(visibleGroups.size() + " 组素材");
        boolean empty = visibleGroups.isEmpty();
        grid.setVisibility(empty ? View.GONE : View.VISIBLE);
        emptyResults.setVisibility(empty ? View.VISIBLE : View.GONE);
        emptyResults.removeAllViews();
        if (empty) {
            emptyResults.addView(text("没有符合当前条件的素材", 15, muted));
            if (!search.isEmpty() || !selectedFilters.isEmpty() || favoritesOnly) {
                emptyResults.addView(button("清除筛选条件", false, () -> {
                    favoritesOnly = false;
                    activeFilters().clear();
                    updateFilters();
                    query.setText("");
                    foreground.removeCallbacks(applySearch);
                    resetGalleryPage();
                }));
            }
        }
    }

    private final class CoverAdapter extends BaseAdapter {
        public int getCount() { return visibleGroups.size(); }
        public Gallery.Group getItem(int index) { return visibleGroups.get(index); }
        public long getItemId(int index) { return index; }
        public View getView(int index, View recycled, ViewGroup parent) {
            CoverCard card = recycled == null ? new CoverCard() : (CoverCard) recycled;
            card.bind(getItem(index));
            return card;
        }
    }

    private final class CoverCard extends LinearLayout {
        final Photo image = new Photo();
        final TextView name = text("", 15, ink), detail = text("", 12, muted);
        Gallery.Group group;
        final TextView pick = button("+", false, () -> togglePick(group.cover));
        CoverCard() {
            super(MainActivity.this);
            setOrientation(VERTICAL);
            setFocusable(true);
            setClipToOutline(true);
            FrameLayout photo = new FrameLayout(MainActivity.this);
            image.setScaleType(ImageView.ScaleType.CENTER_CROP);
            image.setBackgroundColor(surface);
            photo.addView(image, -1, -1);
            pick.setTypeface(null, Typeface.BOLD);
            pick.setTextSize(20);
            pick.setPadding(0, 0, 0, 0);
            FrameLayout.LayoutParams badge = new FrameLayout.LayoutParams(dp(48), dp(48), Gravity.END | Gravity.TOP);
            badge.setMargins(dp(6), dp(6), dp(6), dp(6));
            photo.addView(pick, badge);
            addView(photo, -1, dp(148));
            name.setSingleLine(true);
            name.setEllipsize(TextUtils.TruncateAt.END);
            name.setTypeface(null, Typeface.BOLD);
            name.setPadding(dp(10), dp(8), dp(8), 0);
            addView(name);
            detail.setSingleLine(true);
            detail.setEllipsize(TextUtils.TruncateAt.END);
            detail.setPadding(dp(10), dp(2), dp(8), dp(9));
            addView(detail);
            setOnClickListener(view -> showItem(group));
        }
        void bind(Gallery.Group bound) {
            group = bound;
            Gallery.Item item = group.cover;
            boolean picked = picks.containsKey(item.id);
            boolean anyPicked = picked || group.views.stream().anyMatch(view -> picks.containsKey(view.id));
            setBackground(round(anyPicked ? selected : panel, 14));
            name.setText(item.name);
            String type = group.views.size() > 1 ? group.views.size() + " 张视图" : item.filterLabel();
            detail.setText(type + (isFavorite(group) ? " · 已收藏" : "") + (anyPicked ? " · 已选" : ""));
            setContentDescription(item.name + "，" + detail.getText() + "，查看详情");
            pick.setText(picked ? "✓" : "+");
            pick.setTextColor(picked ? onAccent : accent);
            pick.setBackground(round(picked ? accent : panel, 22));
            pick.setContentDescription((picked ? "移出组合，" : "加入组合，") + item.name + (item.angle.isEmpty() ? "" : "，" + item.angle));
            bindImage(image, item, true);
        }
    }

    private void togglePick(Gallery.Item item) {
        if (picks.remove(item.id) != null) {
            originals.remove(item.id);
            textOnly.remove(item.id);
        } else picks.put(item.id, item);
        covers.notifyDataSetChanged();
        updateReview();
    }

    private final class Photo extends ImageView {
        Gallery.Item item;
        Runnable pending;
        Photo() { super(MainActivity.this); }
    }

    private ImageView preview(Gallery.Item item, boolean thumb) {
        Photo image = new Photo();
        image.setBackground(round(surface, 10));
        image.setClipToOutline(true);
        image.setScaleType(thumb ? ImageView.ScaleType.CENTER_CROP : ImageView.ScaleType.FIT_CENTER);
        bindImage(image, item, thumb);
        return image;
    }

    private void bindImage(Photo image, Gallery.Item item, boolean thumb) {
        Gallery source = gallery;
        if (source == null || photoWorker.isShutdown()) return;
        String path = thumb ? item.thumb : item.image;
        if (image.item == item) return;
        if (image.pending != null) photoWorker.remove(image.pending);
        image.pending = null;
        image.item = item;
        image.setContentDescription(null);
        Bitmap cached = thumb ? thumbs.get(path) : null;
        image.setImageBitmap(cached);
        if (cached != null) return;
        Runnable load = () -> {
            long max = thumb ? 1024 * 1024 : Gallery.COMPOSITION_LIMIT;
            Bitmap bitmap;
            try {
                BitmapFactory.Options options = new BitmapFactory.Options();
                options.inJustDecodeBounds = true;
                try (InputStream input = source.open(path, max)) { BitmapFactory.decodeStream(input, null, options); }
                options.inSampleSize = 1;
                int maxSide = thumb ? 400 : 1200;
                while (Math.max(options.outWidth, options.outHeight) / options.inSampleSize > maxSide * 2) options.inSampleSize *= 2;
                options.inJustDecodeBounds = false;
                try (InputStream input = source.open(path, max)) { bitmap = BitmapFactory.decodeStream(input, null, options); }
            } catch (IOException | IllegalStateException error) {
                bitmap = null;
            }
            Bitmap decoded = bitmap;
            foreground.post(() -> {
                if (photoWorker.isShutdown() || gallery != source) return;
                if (thumb && decoded != null) thumbs.put(path, decoded);
                if (image.item != item) return;
                image.pending = null;
                image.setImageBitmap(decoded);
                if (decoded == null) image.setContentDescription("图片无法读取");
            });
        };
        image.pending = load;
        photoWorker.execute(load);
    }

    private void showItem(Gallery.Group group) {
        LinearLayout body = dialogBody();
        LinearLayout image = column();
        body.addView(image);
        LinearLayout angles = row();
        if (group.views.size() > 1) {
            HorizontalScrollView strip = new HorizontalScrollView(this);
            strip.addView(angles);
            body.addView(strip);
        }
        Gallery.Item[] current = {group.cover};
        body.addView(button("保存图片", false, () -> saveImage(current[0])));
        TextView description = text("", 14, muted);
        body.addView(description);
        boolean portrait = "人脸".equals(group.cover.role);
        AlertDialog dialog = new AlertDialog.Builder(this).setTitle(group.cover.name).setView(wrap(body))
                .setNegativeButton("关闭", null)
                .setNeutralButton("收藏", null)
                .setPositiveButton("加入组合", (confirmed, which) -> {
                    togglePick(portrait ? group.cover : current[0]);
                }).create();
        dialog.show();
        Runnable refresh = () -> {
            Gallery.Item shown = current[0];
            image.removeAllViews();
            image.addView(preview(shown, false), new LinearLayout.LayoutParams(-1, dp(245)));
            description.setText(describe(shown));
            Gallery.Item choice = portrait ? group.cover : shown;
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setText(picks.containsKey(choice.id)
                    ? "移出组合" : portrait ? "加入人物" : "加入组合");
            dialog.getButton(AlertDialog.BUTTON_NEUTRAL).setText(isFavorite(group) ? "取消收藏" : "收藏");
            for (int i = 0; i < angles.getChildCount(); i++) {
                TextView control = (TextView) angles.getChildAt(i);
                boolean active = group.views.get(i) == shown;
                control.setSelected(active);
                control.setTextColor(active ? onAccent : muted);
                control.setBackground(round(active ? accent : surface, 10));
            }
        };
        if (group.views.size() > 1) {
            for (Gallery.Item view : group.views) {
                String label = view.angle.isEmpty() ? "参考 " + (angles.getChildCount() + 1) : view.angle;
                TextView control = chip(label, view == current[0], () -> { current[0] = view; refresh.run(); });
                control.setMaxWidth(dp(150));
                control.setMaxLines(1);
                control.setEllipsize(android.text.TextUtils.TruncateAt.END);
                LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-2, -2);
                params.rightMargin = dp(6);
                angles.addView(control, params);
            }
        }
        dialog.getButton(AlertDialog.BUTTON_NEUTRAL).setOnClickListener(control -> {
            if (isFavorite(group)) {
                for (Gallery.Item item : group.views) {
                    favorites.remove(item.id);
                    favorites.removeAll(item.previousIds);
                }
            } else favorites.add(group.cover.id);
            getPreferences(MODE_PRIVATE).edit().putStringSet("favorites", new HashSet<>(favorites)).apply();
            dialog.getButton(AlertDialog.BUTTON_NEUTRAL).setText(isFavorite(group) ? "取消收藏" : "收藏");
            renderGallery();
        });
        refresh.run();
    }

    private String savedImageName(Gallery.Item item) {
        String name = Gallery.safeLabel(item.name, 70);
        String angle = Gallery.safeLabel(item.angle, 40);
        if (name.isEmpty()) name = "绘图素材";
        if (!angle.isEmpty() && !angle.equals(name)) name += "·" + angle;
        return name + (item.image.endsWith(".png") ? ".png" : ".jpg");
    }

    private String imageMimeType(Gallery.Item item) {
        return item.image.endsWith(".png") ? "image/png" : "image/jpeg";
    }

    private void saveImage(Gallery.Item item) {
        if (busy) { toast("正在处理，请稍候。"); return; }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            writeImage(item, null);
        } else {
            pendingImageId = item.id;
            Intent location = new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                    .setType(imageMimeType(item)).putExtra(Intent.EXTRA_TITLE, savedImageName(item));
            try {
                startActivityForResult(location, SAVE_IMAGE);
            } catch (ActivityNotFoundException error) {
                pendingImageId = null;
                toast("找不到系统文件保存界面。");
            }
        }
    }

    private void writeImage(Gallery.Item item, Uri destination) {
        busy = true;
        Gallery source = gallery;
        worker.execute(() -> {
            Uri created = null;
            try (InputStream input = source.open(item.image, Gallery.COMPOSITION_LIMIT)) {
                if (destination == null) {
                    ContentValues row = new ContentValues();
                    row.put(MediaStore.MediaColumns.DISPLAY_NAME, savedImageName(item));
                    row.put(MediaStore.MediaColumns.MIME_TYPE, imageMimeType(item));
                    row.put(MediaStore.MediaColumns.RELATIVE_PATH, Environment.DIRECTORY_PICTURES + "/绘图组合");
                    row.put(MediaStore.MediaColumns.IS_PENDING, 1);
                    created = getContentResolver().insert(
                            MediaStore.Images.Media.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY), row);
                    if (created == null) throw new IOException("无法创建相册图片。");
                }
                try (OutputStream output = getContentResolver().openOutputStream(destination == null ? created : destination)) {
                    if (output == null) throw new IOException("无法打开保存位置。");
                    Gallery.copy(input, output, Gallery.COMPOSITION_LIMIT);
                }
                if (created != null) {
                    ContentValues published = new ContentValues();
                    published.put(MediaStore.MediaColumns.IS_PENDING, 0);
                    if (getContentResolver().update(created, published, null, null) != 1)
                        throw new IOException("无法在相册显示图片。");
                }
            } catch (Exception error) {
                if (created != null) {
                    try { getContentResolver().delete(created, null, null); }
                    catch (RuntimeException cleanup) { error.addSuppressed(cleanup); }
                }
                fail("保存图片失败", error);
                return;
            }
            runOnUiThread(() -> {
                toast(destination == null ? "已保存到相册「绘图组合」" : "图片已保存");
                finishWork();
            });
        });
    }

    private void updateReview() {
        review.setText("查看组合 · " + picks.size() + " 张");
        review.setEnabled(!picks.isEmpty());
        review.setTextColor(picks.isEmpty() ? muted : onAccent);
        review.setBackground(round(picks.isEmpty() ? surface : accent, 12));
    }

    private void randomize() {
        if (gallery == null || gallery.items.isEmpty()) { toast(busy ? "素材正在读取中。" : "图库暂无素材。"); return; }
        LinkedHashMap<String, Gallery.Item> picked = new LinkedHashMap<>();
        Random random = new Random();
        String[] roles = Gallery.ROLES;
        for (String role : roles) {
            Gallery.Item item = gallery.roles.get(role).draw(lastRandom.get(role), random);
            if (item != null) {
                picked.put(role, item);
                lastRandom.put(role, item.id);
            }
        }
        if (picked.isEmpty()) { toast("当前素材里没有可随机的参考。"); return; }
        showRandomDialog(picked);
    }

    private void showRandomDialog(LinkedHashMap<String, Gallery.Item> picked) {
        LinearLayout body = dialogBody();
        for (Map.Entry<String, Gallery.Item> entry : picked.entrySet()) {
            Gallery.Item item = entry.getValue();
            LinearLayout itemRow = row();
            itemRow.setGravity(Gravity.CENTER_VERTICAL);
            itemRow.addView(preview(item, true), new LinearLayout.LayoutParams(dp(46), dp(50)));
            TextView label = text("  " + entry.getKey() + " · " + item.category + " / " + item.name, 14, ink);
            label.setMaxLines(2);
            itemRow.addView(label, new LinearLayout.LayoutParams(0, -2, 1));
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, -2);
            lp.topMargin = dp(6);
            body.addView(itemRow, lp);
        }
        AlertDialog dialog = new AlertDialog.Builder(this).setTitle("随机组合").setView(wrap(body))
                .setNeutralButton("再来一批", null).setNegativeButton("取消", null)
                .setPositiveButton("用这组", null).create();
        dialog.setOnShowListener(event -> {
            dialog.getButton(AlertDialog.BUTTON_NEUTRAL).setOnClickListener(view -> {
                dialog.dismiss();
                randomize();
            });
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(view -> {
                picks.clear();
                originals.clear();
                textOnly.clear();
                for (Gallery.Item item : picked.values()) picks.put(item.id, item);
                renderGallery();
                updateReview();
                toast("已加入组合，点底部查看组合");
                dialog.dismiss();
            });
        });
        dialog.show();
    }

    private void showReview() {
        if (busy || picks.isEmpty()) { toast("请先选择参考图。"); return; }
        LinearLayout body = dialogBody();
        Spinner mode = spinner("组合生图", "只换服饰", "只换脸");
        Spinner size = spinner("竖图 · 1024 × 1536", "方图 · 1024 × 1024", "横图 · 1536 × 1024");
        mode.setSelection(reviewMode);
        size.setSelection(reviewSize);
        body.addView(text("创作用途", 13, muted));
        body.addView(mode);
        body.addView(text("画幅", 13, muted));
        body.addView(size);
        TextView usedCount = text("", 13, muted);
        usedCount.setTypeface(null, Typeface.BOLD);
        usedCount.setPadding(0, dp(12), 0, dp(8));
        body.addView(usedCount);
        Map<String, CheckBox> imageOptions = new LinkedHashMap<>();
        Map<String, CheckBox> originalOptions = new LinkedHashMap<>();
        Map<String, TextView> usageLabels = new LinkedHashMap<>();
        Runnable updateUsage = () -> {
            Set<String> used = new HashSet<>();
            for (Gallery.Item item : currentItems(mode.getSelectedItemPosition())) used.add(item.id);
            usedCount.setText("本次使用 " + used.size() + " 张 · 共选 " + picks.size() + " 张");
            for (Map.Entry<String, TextView> entry : usageLabels.entrySet()) {
                String id = entry.getKey();
                boolean active = used.contains(id);
                entry.getValue().setTextColor(active ? accent : muted);
                entry.getValue().setText(!active ? "本次未使用" : textOnly.contains(id) ? "文字参考" : "本次使用");
                if (imageOptions.containsKey(id)) imageOptions.get(id).setEnabled(active);
                if (originalOptions.containsKey(id)) originalOptions.get(id).setEnabled(active && !textOnly.contains(id));
            }
        };
        for (Gallery.Item item : picks.values()) {
            LinearLayout entry = column();
            entry.setPadding(dp(10), dp(8), dp(10), dp(6));
            entry.setBackground(round(paper, 12));
            LinearLayout itemRow = row();
            itemRow.setGravity(Gravity.CENTER_VERTICAL);
            itemRow.addView(preview(item, true), new LinearLayout.LayoutParams(dp(48), dp(60)));
            LinearLayout labels = column();
            labels.setPadding(dp(8), 0, dp(8), 0);
            TextView title = text(item.name, 16, ink);
            title.setTypeface(null, Typeface.BOLD);
            labels.addView(title);
            String categoryLabel = item.category;
            if (!item.section.isEmpty() && !item.section.equals(item.category)) categoryLabel += " / " + item.section;
            labels.addView(text(categoryLabel, 13, muted));
            TextView usage = text("", 12, muted);
            labels.addView(usage);
            usageLabels.put(item.id, usage);
            itemRow.addView(labels, new LinearLayout.LayoutParams(0, -2, 1));
            itemRow.addView(button("移除", false, () -> {
                picks.remove(item.id);
                originals.remove(item.id);
                textOnly.remove(item.id);
                imageOptions.remove(item.id);
                originalOptions.remove(item.id);
                usageLabels.remove(item.id);
                body.removeView(entry);
                updateUsage.run();
                renderGallery();
                updateReview();
            }));
            entry.addView(itemRow);
            if (!"人脸".equals(item.role)) {
                CheckBox include = new CheckBox(this);
                include.setText("随 ZIP 导出图片");
                include.setChecked(!textOnly.contains(item.id));
                include.setOnCheckedChangeListener((control, checked) -> {
                    if (checked) textOnly.remove(item.id); else textOnly.add(item.id);
                    updateUsage.run();
                });
                imageOptions.put(item.id, include);
                entry.addView(include);
            }
            if (!item.original.isEmpty()) {
                CheckBox attach = new CheckBox(this);
                attach.setText("附带配对原照");
                attach.setChecked(originals.contains(item.id));
                attach.setOnCheckedChangeListener((control, checked) -> {
                    if (checked) originals.add(item.id); else originals.remove(item.id);
                });
                originalOptions.put(item.id, attach);
                entry.addView(attach);
            }
            LinearLayout.LayoutParams entryParams = new LinearLayout.LayoutParams(-1, -2);
            entryParams.bottomMargin = dp(8);
            body.addView(entry, entryParams);
        }
        mode.setOnItemSelectedListener(new android.widget.AdapterView.OnItemSelectedListener() {
            @Override public void onItemSelected(android.widget.AdapterView<?> parent, View view, int position, long id) {
                updateUsage.run();
            }
            @Override public void onNothingSelected(android.widget.AdapterView<?> parent) {}
        });
        updateUsage.run();
        EditText notes = new EditText(this);
        notes.setHint("本次附加要求（可选）");
        notes.setTextSize(15);
        notes.setFilters(new android.text.InputFilter[]{new android.text.InputFilter.LengthFilter(16000)});
        notes.setText(reviewNotes);
        body.addView(notes);
        AlertDialog dialog = new AlertDialog.Builder(this).setTitle("生图组合").setView(wrap(body))
                .setNeutralButton("关闭", null).setNegativeButton("复制提示词", null)
                .setPositiveButton("导出 ZIP", null).create();
        dialog.setOnDismissListener(event -> {
            reviewMode = mode.getSelectedItemPosition();
            reviewSize = size.getSelectedItemPosition();
            reviewNotes = notes.getText().toString();
        });
        dialog.setOnShowListener(event -> {
            dialog.getButton(AlertDialog.BUTTON_NEGATIVE).setOnClickListener(view -> {
                int selectedMode = mode.getSelectedItemPosition();
                List<Gallery.Item> entries = currentItems(selectedMode);
                if (!valid(selectedMode, entries)) return;
                String prompt = prompt(selectedMode, entries, notes.getText().toString().trim());
                ClipboardManager clipboard = (ClipboardManager) getSystemService(CLIPBOARD_SERVICE);
                clipboard.setPrimaryClip(ClipData.newPlainText("生图提示词", prompt));
                toast("已复制提示词");
            });
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(view -> {
                int selectedMode = mode.getSelectedItemPosition();
                List<Gallery.Item> entries = currentItems(selectedMode);
                if (!valid(selectedMode, entries)) return;
                List<Gallery.Item> images = compositionImages(entries);
                if (images.isEmpty()) { toast("请至少勾选一张随 ZIP 导出的图片。"); return; }
                export(images, selectedMode, size.getSelectedItemPosition());
                dialog.dismiss();
            });
        });
        dialog.show();
    }

    private List<Gallery.Item> currentItems(int mode) {
        List<Gallery.Item> entries = new ArrayList<>(picks.values());
        if (mode == 0) {
            Gallery.Item mood = null;
            Gallery.Item face = null;
            for (Gallery.Item item : entries) {
                if ("氛围感".equals(item.role)) mood = item;
                if ("人脸".equals(item.role)) face = item;
            }
            Gallery.Item selectedMood = mood;
            Gallery.Item selectedFace = face;
            entries.removeIf(item -> ("氛围感".equals(item.role) && item != selectedMood)
                    || ("人脸".equals(item.role) && item != selectedFace));
            entries.sort((a, b) -> Integer.compare(Gallery.roleIndex(a.role), Gallery.roleIndex(b.role)));
            return entries;
        }
        Gallery.Item base = null, face = null, outfit = null;
        for (Gallery.Item item : entries) {
            if ("氛围感".equals(item.role)) base = item;
            else if ("人脸".equals(item.role)) face = item;
            else if ("服饰".equals(item.role)) outfit = item;
        }
        entries.clear();
        if (base != null) entries.add(base);
        if (face != null) entries.add(face);
        if (mode == 1 && outfit != null) entries.add(outfit);
        if (mode == 1 && base == null) {
            for (Gallery.Item item : picks.values()) {
                if ("整图参考".equals(item.role)) base = item;
            }
            if (base != null) entries.add(base);
        }
        return entries;
    }

    private boolean valid(int mode, List<Gallery.Item> entries) {
        if (mode == 0 && !entries.isEmpty()) return true;
        boolean face = false, base = false, outfit = false;
        for (Gallery.Item item : entries) {
            face |= "人脸".equals(item.role);
            base |= "氛围感".equals(item.role);
            outfit |= "服饰".equals(item.role);
        }
        if ((mode == 1 && outfit) || (mode == 2 && face && base)) return true;
        toast(mode == 2 ? "请选择人脸和整图底图。" : "请先选择参考图或所需服饰。");
        return false;
    }

    private List<Gallery.Item> compositionImages(List<Gallery.Item> selected) {
        List<Gallery.Item> images = new ArrayList<>();
        for (Gallery.Item item : selected) if (!textOnly.contains(item.id)) images.add(item);
        return gallery.withPersonViews(images);
    }

    private String prompt(int mode, List<Gallery.Item> selected, String notes) {
        List<Gallery.Item> entries = compositionImages(selected);
        List<String> lines = new ArrayList<>();
        if (mode != 0) lines.add(mode == 2 ? "只换脸。" : "只换服饰。");
        int number = 0;
        boolean hasFace = false;
        for (Gallery.Item item : entries) {
            boolean base = mode != 0 && "氛围感".equals(item.role);
            String label = base ? "整图底图" : item.isPose() ? "姿势" : item.category;
            String detail = base ? "" : describe(item);
            String name = item.name;
            if (!item.angle.isEmpty() && !item.angle.equals(name)) name += " · " + item.angle;
            if ("人脸".equals(item.role)) {
                label = hasFace ? "同一人物辅助视图" : "人脸主参考";
                detail = hasFace ? "" : "以这张图确定人物身份。" + (detail.isEmpty() ? "" : " " + detail);
                hasFace = true;
            }
            lines.add(++number + ". " + label + " · " + name +
                    (detail.isEmpty() || detail.equals(name) ? "" : " / " + detail));
        }
        for (int i = 0; i < entries.size(); i++) {
            Gallery.Item item = entries.get(i);
            if (originals.contains(item.id) && !item.original.isEmpty()) {
                lines.add(++number + ". 配对原照（对应第 " + (i + 1) + " 张姿势）");
            }
        }
        for (Gallery.Item item : selected) {
            if (!textOnly.contains(item.id)) continue;
            String label = item.isPose() ? "姿势" : item.category;
            String name = item.name;
            if (!item.angle.isEmpty() && !item.angle.equals(name)) name += " · " + item.angle;
            String detail = describe(item);
            lines.add(label + " · " + name + "（文字参考）" + (detail.isEmpty() ? "" : " / " + detail));
        }
        if (!notes.isEmpty()) lines.add(notes);
        return String.join("\n", lines);
    }

    private String describe(Gallery.Item item) {
        return item.zh.replaceFirst("(?i)^\\s*(?:AI\\s*(?:生成|服饰复刻|辅助|补绘)|AI-generated reference)[。.!！:：]\\s*", "").trim();
    }

    private void export(List<Gallery.Item> references, int mode, int size) {
        if (busy) return;
        busy = true;
        Gallery source = gallery;
        Set<String> paired = new HashSet<>(originals);
        worker.execute(() -> {
            File file = new File(getCacheDir(), "composition-" + System.currentTimeMillis() + ".zip");
            try {
                try (OutputStream output = new FileOutputStream(file)) {
                    source.writeComposition(output, references, paired, MODE_IDS[mode]);
                }
                runOnUiThread(() -> {
                    if (isFinishing() || isDestroyed()) {
                        file.delete();
                        return;
                    }
                    prepared = file;
                    Intent intent = new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                            .setType("application/zip");
                    String stamp = new SimpleDateFormat("yyyy-MM-dd-HHmmss", Locale.ROOT).format(new Date());
                    intent.putExtra(Intent.EXTRA_TITLE, "生图组合-" + MODE_IDS[mode] + "-" + SIZE_IDS[size] + "-" + stamp + ".zip");
                    startActivityForResult(intent, SAVE_ZIP);
                });
            } catch (Exception error) {
                file.delete();
                fail("打包失败", error);
            }
        });
    }

    private void pickPack() {
        if (busy) return;
        startActivityForResult(new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                .setType("*/*"), PICK_PACK);
    }

    @Override protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        Uri uri = data == null ? null : data.getData();
        if (request == SAVE_ZIP) {
            File file = prepared;
            prepared = null;
            if (file == null || result != RESULT_OK || uri == null) {
                if (file != null) file.delete();
                finishWork();
                return;
            }
            busy = true;
            worker.execute(() -> {
                try (InputStream input = new FileInputStream(file);
                     OutputStream output = getContentResolver().openOutputStream(uri)) {
                    if (output == null) throw new IOException("无法打开保存位置。");
                    Gallery.copy(input, output, Gallery.COMPOSITION_LIMIT + 1024 * 1024);
                } catch (Exception error) {
                    fail("保存失败", error);
                    return;
                } finally { file.delete(); }
                runOnUiThread(() -> { toast("生图组合 ZIP 已保存"); finishWork(); });
            });
        } else if (request == SAVE_IMAGE) {
            pendingImageDestination = result == RESULT_OK ? uri : null;
            if (pendingImageDestination == null) pendingImageId = null;
            if (!busy) finishWork();
        } else if (request == PICK_PACK && result == RESULT_OK && uri != null) {
            queueImport(uri);
        }
    }

    private void queueImport(Uri uri) {
        if (desktopVersion != 0) {
            toast("图库随电脑自动同步，请在电脑端入库素材。");
            return;
        }
        pendingImport = uri;
        if (!busy) finishWork();
    }

    private void finishWork() {
        busy = prepared != null;
        if (isDestroyed()) return;
        if (!busy && pendingImageDestination != null) {
            Uri destination = pendingImageDestination;
            String imageId = pendingImageId;
            pendingImageDestination = null;
            pendingImageId = null;
            Gallery.Item item = gallery == null ? null : gallery.byId.get(imageId);
            if (item != null) {
                writeImage(item, destination);
                return;
            }
            toast("找不到要保存的图片。");
        }
        if (!busy && pendingImport != null) {
            Uri next = pendingImport;
            pendingImport = null;
            if (desktopVersion != 0) {
                toast("图库随电脑自动同步，请在电脑端入库素材。");
                return;
            }
            busy = true;
            status.setText("正在合并手机素材…");
            worker.execute(() -> importPack(next));
        }
    }

    private void importPack(Uri uri) {
        File incoming = null, merged = null;
        try {
            incoming = File.createTempFile("incoming-", ".zip", getFilesDir());
            try (InputStream input = getContentResolver().openInputStream(uri);
                 OutputStream output = new FileOutputStream(incoming)) {
                if (input == null) throw new IOException("无法读取所选文件。");
                Gallery.copy(input, output, Gallery.PACK_LIMIT);
            }
            File local = new File(getFilesDir(), "library.zip");
            merged = File.createTempFile("merged-", ".zip", getFilesDir());
            Gallery.MergeCount counts;
            try (Gallery added = new Gallery(incoming);
                 Gallery existing = local.isFile() ? new Gallery(local) : null;
                 ZipOutputStream output = new ZipOutputStream(new FileOutputStream(merged))) {
                counts = Gallery.merge(existing, added, output);
            }
            if (!counts.changed()) {
                runOnUiThread(() -> {
                    status.setText((String) status.getTag());
                    toast("这些素材已经导入");
                    finishWork();
                });
                return;
            }
            try (Gallery validated = new Gallery(merged)) {
                Files.move(merged.toPath(), local.toPath(), StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE);
            }
            Gallery loaded = new Gallery(local);
            runOnUiThread(() -> {
                activate(loaded);
                toast("新增 " + counts.added + " 张，更新 " + counts.updated + " 张");
                finishWork();
            });
        } catch (Exception error) {
            fail("导入失败", error);
        } finally {
            if (incoming != null) incoming.delete();
            if (merged != null) merged.delete();
        }
    }

    private void activate(Gallery loaded) {
        if (isFinishing() || photoWorker.isShutdown()) {
            try { loaded.close(); } catch (IOException ignored) {}
            return;
        }
        if (gallery != null) {
            photoWorker.getQueue().clear();
            try { gallery.close(); } catch (IOException ignored) {}
        }
        List<String> pickedIds = restoredBrowser == null ? new ArrayList<>(picks.keySet()) : restoredBrowser.getStringArrayList("picks");
        String previousCategory = category;
        gallery = loaded;
        picks.clear();
        for (String id : pickedIds) {
            Gallery.Item item = gallery.byId.get(id);
            if (item == null) continue;
            picks.put(id, item);
            if (item.original.isEmpty()) originals.remove(id);
        }
        originals.retainAll(picks.keySet());
        textOnly.retainAll(picks.keySet());
        importButton.setVisibility(desktopVersion == 0 ? View.VISIBLE : View.GONE);
        status.setTag((desktopVersion == 0 ? "素材版本 " + gallery.version
                : "电脑同步 " + gallery.version) + " · " + gallery.items.size() + " 张");
        status.setText((String) status.getTag());
        thumbs.evictAll();
        for (Map.Entry<String, Set<String>> filter : filters.entrySet()) {
            filter.getValue().retainAll(gallery.roles.get(filter.getKey()).sectionCounts.keySet());
        }
        renderTabs();
        renderGallery();
        if (restoredBrowser != null) {
            foreground.removeCallbacks(applySearch);
            if (category.equals(previousCategory)) grid.setSelection(restoredBrowser.getInt("first"));
            restoredBrowser = null;
        }
        updateReview();
    }

    private void fail(String title, Exception error) {
        runOnUiThread(() -> {
            if (isDestroyed()) return;
            if (status.getTag() != null) status.setText((String) status.getTag());
            else status.setText("可以导入电脑工作台的手机素材包。");
            new AlertDialog.Builder(this).setTitle(title)
                    .setMessage(error.getMessage() == null ? "请重试。" : error.getMessage())
                    .setPositiveButton("知道了", null).show();
            finishWork();
        });
    }

    private Spinner spinner(String... values) {
        Spinner spinner = new Spinner(this);
        ArrayAdapter<String> adapter = new ArrayAdapter<>(this, android.R.layout.simple_spinner_item, values);
        adapter.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
        spinner.setAdapter(adapter);
        spinner.setMinimumHeight(dp(44));
        return spinner;
    }

    private ScrollView wrap(LinearLayout content) {
        ScrollView scroll = new ScrollView(this);
        scroll.addView(content);
        return scroll;
    }

    private LinearLayout dialogBody() {
        LinearLayout body = column();
        body.setPadding(dp(20), dp(8), dp(20), dp(8));
        return body;
    }

    private LinearLayout column() {
        LinearLayout layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        return layout;
    }

    private LinearLayout row() { return new LinearLayout(this); }

    private TextView text(String value, int size, int color) {
        TextView view = new TextView(this);
        view.setText(value);
        view.setTextSize(size);
        view.setTextColor(color);
        return view;
    }

    private TextView button(String label, boolean primary, Runnable action) {
        TextView view = text(label, 14, primary ? onAccent : accent);
        view.setGravity(Gravity.CENTER);
        view.setMinHeight(dp(44));
        view.setPadding(dp(10), dp(6), dp(10), dp(6));
        view.setBackground(round(primary ? accent : surface, 12));
        view.setFocusable(true);
        view.setOnClickListener(control -> action.run());
        return view;
    }

    private GradientDrawable round(int color, int radius) {
        GradientDrawable result = new GradientDrawable();
        result.setColor(color);
        result.setCornerRadius(dp(radius));
        return result;
    }

    private int dp(int value) { return Math.round(value * getResources().getDisplayMetrics().density); }
    private void toast(String value) { Toast.makeText(this, value, Toast.LENGTH_SHORT).show(); }
}
