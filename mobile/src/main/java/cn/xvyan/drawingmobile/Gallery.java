package cn.xvyan.drawingmobile;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.Closeable;
import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.text.Collator;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.zip.ZipEntry;
import java.util.zip.ZipFile;
import java.util.zip.ZipOutputStream;

final class Gallery implements Closeable {
    static final long PACK_LIMIT = 768L * 1024 * 1024;
    static final long COMPOSITION_LIMIT = 30L * 1024 * 1024;
    private static final int INDEX_LIMIT = 8 * 1024 * 1024;
    private static final int ITEM_LIMIT = 12000;
    static final String[] ROLES = {"人脸", "服饰", "整图参考", "氛围感"};
    private static final List<String> PERSON_ANGLES = java.util.Arrays.asList("正脸", "正面整体", "侧面整体", "背面整体");
    private final ZipFile archive;
    final List<Item> items = new ArrayList<>();
    final Map<String, Item> byId = new java.util.HashMap<>();
    final Map<String, RoleIndex> roles = new LinkedHashMap<>();

    static final class RoleIndex {
        final List<Group> groups = new ArrayList<>();
        final List<Item> randomPool = new ArrayList<>();
        final Map<String, Integer> sectionCounts = new LinkedHashMap<>();
        final List<String> sections = new ArrayList<>();

        Item draw(String previousId, java.util.Random random) {
            int size = randomPool.size();
            if (size == 0) return null;
            int index = random.nextInt(size);
            if (size > 1 && randomPool.get(index).id.equals(previousId)) {
                index = (index + 1 + random.nextInt(size - 1)) % size;
            }
            return randomPool.get(index);
        }
    }
    final String version;

    Gallery(File file) throws Exception {
        this(file, false);
    }

    Gallery(File file, boolean synced) throws Exception {
        archive = new ZipFile(file);
        try {
            ByteArrayOutputStream indexBytes = new ByteArrayOutputStream();
            try (InputStream input = open("素材索引.json", INDEX_LIMIT)) {
                copy(input, indexBytes, INDEX_LIMIT);
            }
            JSONObject data = new JSONObject(indexBytes.toString("UTF-8"));
            if (!"drawing-mobile-library".equals(data.getString("format")) ||
                    data.getInt("version") != 1) {
                throw new IOException("请选择电脑工作台导出的手机素材包。");
            }
            version = data.getString("revision");
            JSONArray rows = data.getJSONArray("items");
            if ((!synced && rows.length() == 0) || rows.length() > ITEM_LIMIT) {
                throw new IOException("素材索引为空或条目过多。");
            }
            Map<String, Group> grouped = new LinkedHashMap<>();
            for (int i = 0; i < rows.length(); i++) {
                Item item = new Item(rows.getJSONObject(i));
                if (byId.put(item.id, item) != null) throw new IOException("素材编号重复。");
                require(item.image, COMPOSITION_LIMIT);
                require(item.thumb, 1024 * 1024);
                if (!item.original.isEmpty()) require(item.original, COMPOSITION_LIMIT);
                items.add(item);
            }
            Map<String, String> known = new LinkedHashMap<>();
            for (Item item : items) {
                String key = item.groupKey();
                if (!key.equals(item.legacyGroupKey())) {
                    known.merge(item.legacyGroupKey(), key, (first, next) -> first.equals(next) ? first : "");
                }
            }
            for (Item item : items) {
                String key = item.groupKey();
                if (key.equals(item.legacyGroupKey())) {
                    String mapped = known.get(key);
                    if (mapped != null && !mapped.isEmpty()) key = mapped;
                }
                grouped.computeIfAbsent(key, ignored -> new Group()).add(item);
            }
            for (String role : ROLES) roles.put(role, new RoleIndex());
            for (Group group : grouped.values()) {
                Item cover = group.cover;
                RoleIndex index = roles.get(cover.role);
                index.groups.add(group);
                index.sectionCounts.merge(cover.filterLabel(), 1, Integer::sum);
                if ("人脸".equals(cover.role)) index.randomPool.add(cover);
            }
            for (Item item : items) {
                if (!"人脸".equals(item.role)) roles.get(item.role).randomPool.add(item);
            }
            Collator order = Collator.getInstance(Locale.CHINA);
            for (RoleIndex index : roles.values()) {
                index.sections.addAll(index.sectionCounts.keySet());
                index.sections.sort(order);
            }
            List<String> outfits = roles.get("服饰").sections;
            for (String season : new String[]{"冬季", "秋季", "夏季", "春季"}) {
                if (outfits.remove(season)) outfits.add(0, season);
            }
        } catch (Exception error) {
            archive.close();
            throw error;
        }
    }

    private ZipEntry require(String path, long limit) throws IOException {
        ZipEntry entry = archive.getEntry(path);
        if (entry == null || entry.isDirectory() || entry.getSize() < 1 || entry.getSize() > limit)
            throw new IOException("素材包缺少有效文件：" + path);
        return entry;
    }

    InputStream open(String path, long limit) throws IOException {
        return archive.getInputStream(require(path, limit));
    }

    long imageSize(String path) throws IOException {
        return require(path, COMPOSITION_LIMIT).getSize();
    }

    static final class MergeCount {
        final int added, updated;
        MergeCount(int added, int updated) { this.added = added; this.updated = updated; }
        boolean changed() { return added + updated > 0; }
    }

    static MergeCount merge(Gallery existing, Gallery incoming, ZipOutputStream output) throws Exception {
        Map<String, Item> items = new LinkedHashMap<>();
        if (existing != null) for (Item item : existing.items) items.put(item.id, item);
        Set<String> changes = new HashSet<>();
        int added = 0, updated = 0;
        Set<String> aliases = new HashSet<>();
        for (Item item : items.values()) aliases.addAll(item.previousIds);
        for (Item item : incoming.items) aliases.addAll(item.previousIds);
        for (String alias : aliases) {
            Item old = items.get(alias);
            if (old != null && old.role.equals("氛围感")) {
                items.remove(alias);
                updated++;
            }
        }
        for (Item item : incoming.items) {
            if (item.role.equals("氛围感") && aliases.contains(item.id)) continue;
            Item old = items.get(item.id);
            if (old == null) added++;
            else if (existing.same(old, incoming, item)) continue;
            else updated++;
            items.put(item.id, item);
            changes.add(item.id);
        }
        MergeCount counts = new MergeCount(added, updated);
        if (!counts.changed()) return counts;
        if (items.size() > ITEM_LIMIT) throw new IOException("图库条目过多。");
        JSONArray rows = new JSONArray();
        int number = 0;
        for (Item item : items.values()) {
            Gallery source = changes.contains(item.id) ? incoming : existing;
            number++;
            String image = source.transfer(output, item.image, "images", number, COMPOSITION_LIMIT);
            String thumb = source.transfer(output, item.thumb, "thumbs", number, 1024 * 1024);
            JSONObject row = item.reference(image);
            row.remove("file");
            row.put("id", item.id).put("image", image).put("thumb", thumb);
            if (!item.previousIds.isEmpty()) row.put("previous_ids", new JSONArray(item.previousIds));
            if (!item.original.isEmpty()) {
                row.put("original", source.transfer(output, item.original, "originals", number, COMPOSITION_LIMIT))
                        .put("source_path", item.sourcePath);
            }
            rows.put(row);
        }
        byte[] index = new JSONObject().put("format", "drawing-mobile-library").put("version", 1)
                .put("revision", incoming.version).put("items", rows).toString().getBytes(StandardCharsets.UTF_8);
        if (index.length > INDEX_LIMIT) throw new IOException("图库索引过长。");
        output.putNextEntry(new ZipEntry("素材索引.json"));
        output.write(index);
        output.closeEntry();
        return counts;
    }

    private boolean same(Item a, Gallery incoming, Item b) throws JSONException {
        return a.reference("").toString().equals(b.reference("").toString())
                && a.previousIds.equals(b.previousIds) && a.sourcePath.equals(b.sourcePath)
                && sameFile(a.image, incoming, b.image) && sameFile(a.thumb, incoming, b.thumb)
                && sameFile(a.original, incoming, b.original);
    }

    private boolean sameFile(String first, Gallery other, String second) {
        if (first.isEmpty() || second.isEmpty()) return first.equals(second);
        ZipEntry a = archive.getEntry(first), b = other.archive.getEntry(second);
        return a.getSize() == b.getSize() && a.getCrc() == b.getCrc()
                && first.substring(first.lastIndexOf('.')).equals(second.substring(second.lastIndexOf('.')));
    }

    private String transfer(ZipOutputStream zip, String file, String folder, int number, long limit) throws IOException {
        ZipEntry source = require(file, limit);
        String target = folder + "/" + number + file.substring(file.lastIndexOf('.'));
        ZipEntry entry = new ZipEntry(target);
        entry.setMethod(ZipEntry.STORED);
        entry.setSize(source.getSize());
        entry.setCrc(source.getCrc());
        zip.putNextEntry(entry);
        try (InputStream input = archive.getInputStream(source)) { copy(input, zip, limit); }
        zip.closeEntry();
        return target;
    }

    static final class Item {
        final String id, role, category, name, angle, zh, en, image, thumb, original, sourcePage, sourcePath, personGroup;
        final String groupId, section, searchText;
        final boolean cover;
        final List<String> previousIds = new ArrayList<>();

        Item(JSONObject row) throws JSONException, IOException {
            id = row.getString("id");
            String oldCategory = row.getString("category");
            category = "整图参考".equals(oldCategory) ? "氛围感" : canonicalCategory(oldCategory);
            role = "氛围感".equals(category) ? category : canonicalCategory(row.getString("role"));
            JSONArray aliases = row.optJSONArray("previous_ids");
            if (aliases != null && "氛围感".equals(role)) {
                for (int i = 0; i < aliases.length(); i++) {
                    String alias = aliases.getString(i);
                    if (!alias.matches("[a-f0-9]{32}") || alias.equals(id)) throw new IOException("旧素材编号无效。");
                    previousIds.add(alias);
                }
            }
            name = row.getString("name");
            angle = row.optString("angle");
            personGroup = row.optString("person_group");
            groupId = row.optString("group_id");
            section = row.optString("section");
            cover = row.optBoolean("cover");
            zh = row.optString("zh");
            en = row.optString("en");
            searchText = (name + " " + category + " " + section + " " + angle + " " + zh).toLowerCase(Locale.ROOT);
            image = row.getString("image");
            thumb = row.getString("thumb");
            original = row.optString("original");
            sourcePage = row.optString("source_page");
            sourcePath = row.optString("source_path");
            if (roleIndex(role) == ROLES.length || !image.matches("images/[0-9]+\\.(jpg|png)") ||
                    !thumb.matches("thumbs/[0-9]+\\.jpg") ||
                    (!original.isEmpty() && (!isPose() || !original.matches("originals/[0-9]+\\.(jpg|png)"))))
                throw new IOException("素材条目格式无效。");
        }

        boolean isPose() {
            return "姿势".equals(category) || "深度姿势".equals(category);
        }

        String groupKey() {
            if ("人脸".equals(role) && !personGroup.isEmpty()) return role + "/" + personGroup;
            if (!groupId.isEmpty()) return role + "/" + groupId;
            return legacyGroupKey();
        }

        String legacyGroupKey() { return role + "/" + category + "/" + name; }

        String filterLabel() {
            if ("人脸".equals(role)) return name;
            return section.isEmpty() ? category : section;
        }

        JSONObject reference(String file) throws JSONException {
            JSONObject entry = new JSONObject();
            entry.put("role", role).put("category", category).put("name", name)
                    .put("angle", angle).put("zh", zh).put("en", en).put("file", file);
            if (!sourcePage.isEmpty()) entry.put("source_page", sourcePage);
            if (!personGroup.isEmpty()) entry.put("person_group", personGroup);
            if (!groupId.isEmpty()) entry.put("group_id", groupId);
            if (!section.isEmpty()) entry.put("section", section);
            if (cover) entry.put("cover", true);
            return entry;
        }
    }

    static final class Group {
        final List<Item> views = new ArrayList<>();
        Item cover;

        void add(Item item) {
            views.add(item);
            if (cover == null || priority(item) > priority(cover)) cover = item;
        }

        private int priority(Item item) {
            if ("人脸".equals(item.role) && "正脸".equals(item.angle)) return 2;
            return item.cover ? 1 : 0;
        }
    }

    private static String canonicalCategory(String category) {
        switch (category) {
            case "场景":
            case "光影":
            case "质感":
            case "光影与质感":
            case "构图":
            case "表情":
            case "底图":
                return "氛围感";
            default:
                return category;
        }
    }

    static int roleIndex(String role) {
        for (int i = 0; i < ROLES.length; i++) if (ROLES[i].equals(role)) return i;
        return ROLES.length;
    }

    List<Item> withPersonViews(List<Item> selected) {
        List<Item> result = new ArrayList<>();
        for (Item item : selected) {
            result.add(item);
            if (!"人脸".equals(item.role)) continue;
            List<Item> views = new ArrayList<>();
            for (Item candidate : items) {
                if (!"人脸".equals(candidate.role) || candidate.id.equals(item.id)) continue;
                boolean grouped = !item.personGroup.isEmpty() && !candidate.personGroup.isEmpty();
                boolean samePerson = grouped ? item.personGroup.equals(candidate.personGroup)
                        : item.name.equals(candidate.name) && PERSON_ANGLES.contains(candidate.angle);
                if (samePerson) views.add(candidate);
            }
            views.sort((a, b) -> Integer.compare(PERSON_ANGLES.indexOf(a.angle), PERSON_ANGLES.indexOf(b.angle)));
            result.addAll(views);
        }
        return result;
    }

    void writeComposition(OutputStream output, List<Item> selected, Set<String> withOriginal, String mode) throws IOException {
        long total = 0;
        for (Item item : selected) {
            total += imageSize(item.image);
            if (withOriginal.contains(item.id) && !item.original.isEmpty()) total += imageSize(item.original);
        }
        if (total > COMPOSITION_LIMIT) throw new IOException("组合参考超过 30 MB，请减少选图。");
        try (ZipOutputStream zip = new ZipOutputStream(output)) {
            boolean hasFace = false;
            for (int i = 0; i < selected.size(); i++) {
                Item item = selected.get(i);
                String label = item.role;
                if ("人脸".equals(item.role)) {
                    label = hasFace ? "人物辅助" : "人脸主参考";
                    hasFace = true;
                } else if (item.isPose()) label = "姿势";
                else if (!"compose".equals(mode) && "氛围感".equals(item.role)) label = "整图底图";
                String name = safeLabel(item.name, 70);
                String angle = safeLabel(item.angle, 40);
                if (!name.isEmpty() && !name.equals(label)) label += "-" + name;
                if (!angle.isEmpty() && !angle.equals(name)) label += "-" + angle;
                writeImage(zip, item.image, i + 1, label);
            }
            int number = selected.size();
            for (int i = 0; i < selected.size(); i++) {
                Item item = selected.get(i);
                if (withOriginal.contains(item.id) && !item.original.isEmpty())
                    writeImage(zip, item.original, ++number, String.format(Locale.ROOT, "配对原照-对应%02d", i + 1));
            }
        }
    }

    static String safeLabel(String value, int limit) {
        return value.substring(0, Math.min(value.length(), limit)).replaceAll("[<>:\"/\\\\|?*\\x00-\\x1f]", "-")
                .replaceAll("^[ .]+|[ .]+$", "");
    }

    private void writeImage(ZipOutputStream zip, String image, int number, String label) throws IOException {
        String file = String.format(Locale.ROOT, "参考图/%02d-%s%s", number, label, image.substring(image.lastIndexOf('.')));
        zip.putNextEntry(new ZipEntry(file));
        try (InputStream input = open(image, COMPOSITION_LIMIT)) { copy(input, zip, COMPOSITION_LIMIT); }
        zip.closeEntry();
    }

    static void copy(InputStream input, OutputStream output, long limit) throws IOException {
        byte[] buffer = new byte[32768];
        long total = 0;
        for (int read; (read = input.read(buffer)) != -1;) {
            total += read;
            if (total > limit) throw new IOException("文件太大，请缩小素材包。");
            output.write(buffer, 0, read);
        }
    }

    @Override public void close() throws IOException { archive.close(); }
}
