const $ = (id) => document.getElementById(id);
const categories = ['人脸', '服饰', '整图参考', '氛围感'];
const libraryViews = ['姿势', ...categories.filter((category) => category !== '整图参考')];
const libraryCategory = (category) => category === '整图参考' ? '姿势' : category;
const workflowViews = {original: '待审查原图', draft: '工作台成图', negatives: '底片'};
const routes = {all: '全部素材', character: '人物资产', posture: '姿势资产', mood: '氛围感', pose: '姿势', portrait: '人脸', costume: '服饰', pending: '素材待入库', favorites: '收藏', recent: '最近浏览', archive: '成图', posewear: '全部参考', studio: '试穿', ...workflowViews};
const assetTabs = {character: ['portrait'], posture: ['pose'], mood: []};
const upstreamView = routes.posewear;
routes.review = '整体审核';
routes.trash = '待清理';
const nonLibraryViews = [routes.pending, routes.archive, routes.studio, upstreamView, routes.review, routes.trash, ...Object.values(workflowViews)];
const sourceAuthors = {
  'ai-pose-gallery.pages.dev': '@giaaibusi',
  'ai-costume-gallery.pages.dev': '@giaaibusi',
  'ai-portrait-gallery.pages.dev': '@agi_aibusi / CC0',
};
const facets = {
  服饰: {针织: /针织|开衫|毛衣/, 吊带: /吊带|细肩带/, 裙装: /裙/, 外套: /外套|夹克|衬衫|罩衫/, 配饰: /眼镜|皮包|领结|珍珠/},
  人脸: {正脸: /正脸|正面|直视/, 侧脸: /侧脸|侧面|半侧|轮廓|45/, 生活照: /生活照|作品原图|作品截图|作品帧/},
  氛围感: {室内: /卧室|室内|客厅|书房/, 街景: /街道|街角|咖啡馆|店面/, 户外: /庭院|海边|林间|露台/, 摄影棚: /摄影棚|影棚|无缝背景/},
};
const photoFilters = {
  'photo-action': {站姿: /站姿|站立|\bstanding\b/, 坐姿: /坐姿|坐在|坐着|抱膝|撑膝|\b(?:seated|sitting)\b/, 俯卧: /俯卧|趴卧|\bprone\b/, 仰卧: /仰卧|\bsupine\b/, 回眸: /回眸|回头|look(?:ing)? back/, 托腮: /托腮|chin in hand/},
  'photo-camera': {平视: /平视|eye.level/, 俯拍: /俯拍|高机位|high.angle/, 正上方: /正上方|垂直俯拍|顶拍|directly overhead|top.down/, 仰拍: /仰拍|低机位|low.angle/},
  'photo-facing': {正面: /正面|正视|front view/, 斜侧: /斜侧|四分之三|three.quarter/, 侧面: /侧视|侧面|side view/, 背面: /背面|背影|rear view|back view/},
  'photo-framing': {近景: /近景|近距|特写|close.up/, 头肩: /头肩|head.and.shoulders/, 半身: /半身|腰部裁切|upper.body|half.length/, 全身: /全身|full.body|full.length/},
  'photo-light': {直闪: /直闪|机顶闪光|direct flash|on.camera flash/, 暖灯: /暖灯|暖黄灯|暖色店灯|warm (?:practical|shop|lamps?)/, 柔光: /柔光|散射光|diffused light|soft light/, 窗光: /窗光|window light/, 逆光: /逆光|backlit|backlight/, 阴天: /阴天|overcast/},
};
const photoViews = [routes.all, '姿势', '氛围感', '收藏', '最近浏览'];

const views = Object.values(routes);
const store = 'drawing-studio.';
const viewSorts = new Map();
const nameCollator = new Intl.Collator('zh-CN', {numeric: true, sensitivity: 'base'});
const sortOrder = (target = view) => viewSorts.get(target) || 'default';

function read(key, fallback) {
  try {
    return JSON.parse(localStorage.getItem(store + key)) ?? fallback;
  } catch {
    return fallback;
  }
}

function save(key, value) {
  localStorage.setItem(store + key, JSON.stringify(value));
}

function element(tag, text, attributes = {}) {
  const node = document.createElement(tag);
  node.textContent = text;
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  return node;
}

const photo = (src, alt) => element('img', '', {src, alt, loading: 'lazy'});
const photoPreviews = new WeakMap();

function showPhotoPreview(image, original, thumbnail, alt) {
  let poster = photoPreviews.get(image);
  if (!poster) {
    poster = element('img', '', {class: 'photo-placeholder', alt: '', 'aria-hidden': 'true', decoding: 'async'});
    photoPreviews.set(image, poster);
    image.before(poster);
    image.parentElement.classList.add('photo-preview-stack');
    image.classList.add('photo-full');
    image.decoding = 'async';
    image.addEventListener('load', () => {
      image.classList.remove('photo-loading');
      poster.hidden = true;
    });
  }
  image.alt = alt;
  if (image.getAttribute('src') === original && image.complete && image.naturalWidth) return;
  image.classList.add('photo-loading');
  poster.hidden = false;
  poster.src = thumbnail;
  image.src = original;
}

function photoPreviewLink(original, thumbnail, name) {
  const link = element('a', '', {href: original, target: '_blank', rel: 'noreferrer', 'aria-label': '查看照片 ' + name});
  link.append(photo(thumbnail, ''));
  link.onclick = (event) => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    $('photo-preview-title').textContent = name;
    $('photo-preview-original').href = original;
    showPhotoPreview($('photo-preview-image'), original, thumbnail, name);
    $('photo-preview').showModal();
  };
  return link;
}
const button = (label, click, attrs) => {
  const control = element('button', label, {type: 'button', ...attrs});
  control.addEventListener('click', click);
  return control;
};

const rules = {
  人脸: ['以这张人脸主参考锁定同一人物的身份。保留脸部长宽比、额颌轮廓、眉眼间距与眼睑形状、鼻翼与鼻尖、唇形及可辨标记。改变机位、视线或表情时，保留这些特征在新角度下的关系，让眼周、双颊和口周自然联动。按目标场景重建脸、耳、颈肩的透视与受光，保持头身连贯。姿势、服饰和氛围图中的人物五官不参与身份。', 'Use this primary face image to anchor the same person’s identity. Preserve face length and width, forehead and jaw contours, brow and eye spacing, eyelid shape, nose tip and nostrils, lip contours and distinguishing marks. Keep their relationships across changes in angle, gaze or expression. Let the eyes, cheeks and mouth move together naturally, and render the face, ears, neck and shoulders in the target perspective and light. Facial features in pose, outfit and atmosphere references do not contribute to identity.'],
  服饰: ['这张图只提供服饰与配饰。按内外层保留可见的版型、领口、袖口、下摆、配色和面料。取景、环境与光线沿用本轮设置。', 'Use the image for clothing and accessories only. Match the visible cut, neckline, cuffs, hem, color and fabric from inner to outer layers. Follow the current framing, setting and light.'],
  整图参考: ['参考画面中的动作、机位、取景、光线和背景。', 'Match the pose, camera angle, framing, lighting, and setting shown in this reference.'],
  姿势: ['对照机位和裁切，保留人物朝向、重心与支撑、头肩关系、可见手脚落点和遮挡。', 'Preserve the camera angle and crop, body orientation, weight distribution and support, head and shoulder alignment, visible hand and foot placement, and occlusion.'],
  氛围感: ['从有效画幅读取场景、主光与成像、景别裁切和人物神态。按同一光源匹配人物与环境的受光关系，依据本次指定身份和动作落地。', 'Use the visible scene, lighting, photographic rendering, framing and expression as a single mood reference. Match the lighting across the subject and setting while following the selected identity and pose.'],
};
const terms = [
  ['近景', 'close-up'], ['中景', 'medium shot'], ['半身', 'half-length'], ['全身', 'full-length'],
  ['横幅', 'landscape framing'], ['竖幅', 'portrait framing'], ['俯拍', 'high angle'], ['高机位', 'high camera angle'],
  ['回头', 'looking back'], ['回眸', 'looking over the shoulder'], ['闭眼', 'eyes closed'], ['托腮', 'chin resting on hand'],
  ['侧坐', 'sitting sideways'], ['侧身', 'body turned sideways'], ['直视', 'direct gaze'], ['正脸', 'front-facing'], ['侧脸', 'side profile'],
  ['抱膝', 'hugging the knees'], ['持杯', 'holding a cup'], ['捧水', 'cupping water'], ['暖灯', 'warm lamplight'], ['直闪', 'direct flash'],
  ['沙发', 'sofa'], ['露台', 'terrace'], ['卧室', 'bedroom'], ['车窗', 'car window'], ['书桌', 'desk'], ['花店', 'flower shop'],
  ['针织', 'knitwear'], ['吊带', 'spaghetti straps'], ['开衫', 'cardigan'], ['罩衫', 'cover-up'], ['碎花', 'small floral print'],
  ['蕾丝', 'lace'], ['缎面', 'satin'], ['白裙', 'white dress'], ['方领', 'square neckline'], ['珍珠', 'pearls'], ['连帽衫', 'hoodie'],
  ['眼镜', 'eyeglasses'], ['刘海', 'bangs'], ['马尾', 'ponytail'], ['短发', 'short hair'], ['长发', 'long hair'],
];

let catalog = [];
const references = new Map();
const albums = new Map();
let materialFolder;
const materialPath = (id) => materialFolder ? id.replace(/^(参考库|素材库)\//, materialFolder + '/') : id;
const favorites = new Set(read('favorites', []));
let recent = read('recent', []);
const picks = new Map();
const selectionOrder = new Set();
let selectedImages = new Set();
const zipPoseOriginals = new Set();
const zipExcluded = new Set();
let exportingStudio = false;
const isPose = (spec) => spec.group?.subcategory === '姿势';
let view = '全部素材';
let displayed = [];
let active;
let angle = 0;
let waitingFor;
let toastTimer;
let theme = read('theme', matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');

function announce(message) {
  clearTimeout(toastTimer);
  $('toast').textContent = message;
  $('toast').hidden = false;
  toastTimer = setTimeout(() => { $('toast').hidden = true; }, 3200);
}

async function copy(text) {
  if (!text) return;
  try {
    await navigator.clipboard.writeText(text);
    announce('已复制');
  } catch {
    announce('剪贴板不可用，请选中文本后复制。');
  }
}

function setTheme() {
  document.documentElement.dataset.theme = theme;
  $('theme').textContent = theme === 'dark' ? '浅色' : '深色';
  $('theme').setAttribute('aria-label', '切换到' + $('theme').textContent + '主题');
}

function setDensity(compact) {
  document.documentElement.dataset.density = compact ? 'compact' : 'normal';
  $('density').setAttribute('aria-pressed', compact);
}

setDensity(read('compactGallery', false));
$('density').onclick = () => {
  const compact = $('density').getAttribute('aria-pressed') !== 'true';
  setDensity(compact);
  save('compactGallery', compact);
};

function showDirectory(open) {
  document.body.classList.toggle('directory-open', open);
  $('directory-toggle').setAttribute('aria-expanded', open);
}
$('directory-toggle').onclick = () => showDirectory(!document.body.classList.contains('directory-open'));
document.addEventListener('click', (event) => {
  if (document.body.classList.contains('directory-open') && !event.target.closest('#directory-toggle')) showDirectory(false);
});
document.addEventListener('keydown', (event) => {
  if (event.key === 'Escape' && document.body.classList.contains('directory-open')) {
    showDirectory(false);
    $('directory-toggle').focus();
  }
});

function withoutGenerationLabel(text) {
  return text.replace(/^\s*(?:AI\s*(?:生成|服饰复刻|辅助|补绘)|AI-generated reference)[。.!！:：]\s*/i, '');
}

function promptFor(group, image, language) {
  if (image[language]) return withoutGenerationLabel(image[language]);
  const description = `${group.name} ${image.name} ${image.description}`;
  const guide = rules[group.subcategory] || rules[group.category];
  if (language === 'zh') return `${group.name}。${image.description.replace(/[。；]+$/, '')}${image.description ? '。' : ''}${guide[0]}`;
  const keywords = terms.filter(([keyword]) => description.includes(keyword)).map(([, english]) => english);
  return `${keywords.length ? `Visible cues: ${keywords.join(', ')}. ` : ''}${guide[1]}`;
}

function selectedPhotoConditions() {
  if ($('photo-conditions').hidden) return [];
  return Object.entries(photoFilters).map(([id, options]) => options[$(id).value]).filter(Boolean);
}

function syncPhotoConditions() {
  const count = selectedPhotoConditions().length;
  $('photo-condition-count').textContent = count ? ` · ${count}` : '';
  $('clear-conditions').disabled = !count;
}

function resetPhotoConditions() {
  for (const id of Object.keys(photoFilters)) $(id).value = '';
  syncPhotoConditions();
}

const localSearchLabels = new WeakMap();
const remoteSearchLabels = new WeakMap();

function matching(category = view, query = $('query').value.trim().toLowerCase().split(/\s+/).filter(Boolean), combined = false) {
  let groups = view === '最近浏览' ? recent.map((id) => albums.get(id)).filter(Boolean) : catalog;
  if (category === routes.character) groups = groups.filter((group) => group.category === '人脸');
  else if (category === routes.posture) groups = groups.filter((group) => group.subcategory === '姿势');
  else if (libraryViews.includes(category)) {
    groups = groups.filter((group) => libraryCategory(group.subcategory) === category);
  }
  if (view === '收藏') groups = groups.filter((group) => favorites.has(group.id));
  const activePhotoFilters = selectedPhotoConditions();
  const facet = combined ? '' : $('facet').value;
  return groups.map((group) => {
    const match = group.images.find((image) => {
      if (query.length || facet) {
        let label = localSearchLabels.get(image);
        if (label === undefined) {
          label = `${group.name} ${libraryCategory(group.subcategory)} ${image.terms} ${promptFor(group, image, 'zh')} ${promptFor(group, image, 'en')}`.toLowerCase();
          localSearchLabels.set(image, label);
        }
        if (facet && !facets[category]?.[facet]?.test(label) && !label.includes(facet.toLowerCase())) return false;
        if (!query.every((term) => label.includes(term))) return false;
      }
      if (!activePhotoFilters.length) return true;
      const photoLabel = `${group.name} ${image.name} ${image.angle ?? ''} ${image.terms} ${image.description} ${image.zh ?? ''} ${image.en ?? ''}`.toLowerCase();
      return activePhotoFilters.every((filter) => filter.test(photoLabel));
    });
    return match ? {group, image: group.category === '人脸' ? group.images[0] : match} : null;
  }).filter(Boolean);
}

function sortGallery(rows) {
  const [field, direction] = sortOrder().split('-');
  if (!direction) return rows;
  const sortKey = ({local, remote}) => {
    const [type, row] = remote || [];
    const name = local ? local.group.name : row[1] || row[3];
    const id = local ? local.image.id : row[8][0][2];
    const fileInfo = local?.image.fileInfo || row?.[12];
    if (field === 'name') return {name, value: name};
    if (field === 'type') return {name, value: id.split('.').at(-1)};
    if (field === 'number') return {name, value: row?.[3] || name};
    if (field === 'favorite') return {name, value: Number(local ? favorites.has(local.group.id) : posewearStars.has(posewearKey(type, row)))};
    if (field === 'rating') {
      const images = local ? local.group.images : row[8].map((photo) => references.get(photo[2])?.image);
      return {name, value: Math.max(0, ...images.map((image) => image?.stars || 0))};
    }
    return {name, value: fileInfo?.[field]};
  };
  const directionSign = direction === 'desc' ? -1 : 1;
  return rows.map((row) => ({row, ...sortKey(row)})).sort((a, b) => {
    if (a.value == null || b.value == null) {
      return Number(a.value == null) - Number(b.value == null) || nameCollator.compare(a.name, b.name);
    }
    const difference = typeof a.value === 'number' ? a.value - b.value : nameCollator.compare(a.value, b.value);
    return directionSign * difference || nameCollator.compare(a.name, b.name);
  }).map(({row}) => row);
}

function favorite(group) {
  if (favorites.has(group.id)) favorites.delete(group.id);
  else favorites.add(group.id);
  save('favorites', [...favorites]);
  if ($('detail').open) syncFavorite();
  syncInspectorActions();
}

function renderCards(resetGallery = false) {
  const stage = workflowStage();
  if (stage) {
    $('cards').replaceChildren();
    $('empty').hidden = true;
    loadWorkflow(stage);
    return;
  }
  if (view === routes.review || view === routes.trash) {
    $('cards').replaceChildren();
    $('empty').hidden = true;
    const kind = view === routes.review ? 'review' : 'trash';
    loadReviewList(kind, reviewPages[kind]);
    return;
  }
  if (view === routes.pending) {
    loadPending();
    return;
  }
  if (showsPoseWear()) {
    $('cards').replaceChildren();
    $('empty').hidden = true;
    if (!posewearIndex) $('posewear-page').textContent = '读取本机素材中…';
    renderPoseWear(resetGallery === true);
    return;
  }
  if (nonLibraryViews.includes(view)) {
    $('cards').replaceChildren();
    $('empty').hidden = true;
    return;
  }
  displayed = sortGallery(matching().map((local) => ({local}))).map(({local}) => local);
  $('count').textContent = `${displayed.length} 组`;
  $('random').disabled = !displayed.length;
  $('empty').hidden = !!displayed.length;
  $('empty').textContent = $('query').value || $('facet').value
    || (photoViews.includes(view) && Object.keys(photoFilters).some((id) => $(id).value)) ? '没有找到匹配的素材，试试其他关键词。' : '这里还没有本地素材。';
  $('cards').replaceChildren(...displayed.map(localCard));
  syncInspectorPage(displayed.map((local) => ({local})));
}

function localCard({group, image}) {
    const card = element('article', '', {class: group.category === '氛围感' ? 'card scene-card' : 'card'});
    const open = galleryOpen(group.name, {local: {group, image}}, () => openDetail(group, image));
    const info = element('span', '', {class: 'card-info'});
    const visible = group.images;
    const score = Math.max(...visible.map((entry) => entry.stars));
    const viewsReady = new Set(visible.map((entry) => entry.character_view).filter(Boolean));
    const count = viewsReady.size ? `四视图 ${viewsReady.size}/4` : `${visible.length} 张`;
    info.append(element('strong', group.name), element('span', `${libraryCategory(group.subcategory)} / ${count}${score ? ` / ★ ${score}` : ''}`));
    open.append(photo(image.thumb, ''), info);
    const starred = button('', () => {
      favorite(group);
      if (view === '收藏') renderCards();
      else syncStar();
    }, {class: 'star'});
    function syncStar() {
      const selected = favorites.has(group.id);
      starred.textContent = selected ? '♥' : '♡';
      starred.setAttribute('aria-pressed', selected);
      starred.setAttribute('aria-label', `收藏${group.name}`);
    }
    syncStar();
    const add = button('+', () => {
      if (waitingFor === group.category) {
        setPick(group.category, {...image, group});
        openStudio();
        return;
      }
      const selected = selectedImages.has(image.id);
      if (selected) removeReference(image.id);
      else setPick(group.category, {...image, group});
      announce(selected ? '已移出组合' : '已加入生图组合');
    }, {class: 'star add', 'data-local-pick': image.id, 'aria-label': `组合使用${group.name}`});
    add.hidden = batchMode || !!image.character_view && image.character_view !== '正脸';
    starred.hidden = batchMode;
    syncLocalPickButton(add);
    card.append(open, starred, add);
    return card;
}

function selectView(nextView, resetGallery = true) {
  view = nextView;
  if (nonLibraryViews.includes(view) && !showsPoseWear()) syncInspectorPage([]);
  if (!showsPoseWear() || waitingFor) batchMode = false;
  $('batch-mode').hidden = !!waitingFor;
  $('batch-mode').setAttribute('aria-pressed', batchMode);
  $('library').hidden = view === '试穿';
  $('studio').hidden = view !== '试穿';
  if (view === '试穿' && document.querySelector('.studio-history').open) {
    loadHistory();
  }
  $('query').value = '';
  $('count').textContent = '';
  $('filters').hidden = nonLibraryViews.includes(view) || showsPoseWear();
  $('local-category').hidden = ![routes.all, ...libraryViews].includes(view);
  $('local-category').value = Object.keys(routes).find((key) => routes[key] === view) || 'all';
  $('posewear-catalog').hidden = !showsPoseWear();
  $('import-open').hidden = [routes.review, routes.trash, routes.pending, routes.archive, routes.draft, routes.negatives].includes(view);
  $('archive-tools').hidden = view !== routes.archive;
  $('workflow-tools').hidden = !workflowStage();
  const inLibrary = showsPoseWear() || !nonLibraryViews.includes(view);
  $('navigation').hidden = !inLibrary;
  $('gallery-sorts').hidden = !inLibrary;
  $('result-sort').value = sortOrder();
  for (const link of $('workflow-nav').querySelectorAll('a')) {
    if (link.hash === '#posewear' ? inLibrary : routes[link.hash.slice(1)] === view) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  }
  $('pending-tools').hidden = view !== routes.pending;
  $('pending-filters').hidden = view !== routes.pending;
  $('pending-approval').hidden = true;
  $('review-tools').hidden = view !== routes.review;
  $('trash-tools').hidden = view !== routes.trash;
  $('facet').hidden = !facets[view] || !!waitingFor;
  const conditions = $('photo-conditions');
  if (showsPoseWear()) $('posewear-facets').after(conditions);
  else $('filters').after(conditions);
  conditions.hidden = showsPoseWear()
    ? !['', 'posture', 'mood'].includes($('posewear-category').value) : !photoViews.includes(view);
  if (resetGallery) resetPhotoConditions();
  $('facet').replaceChildren(element('option', '全部细类', {value: ''}), ...Object.keys(facets[view] || {}).map((label) => element('option', label, {value: label})));
  $('section-title').textContent = waitingFor ? `为组合选择${libraryCategory(waitingFor)}` : view;
  for (const entry of $('navigation').querySelectorAll('button')) {
    const category = $('posewear-category').value;
    const selected = view === upstreamView && category
      ? entry.dataset.remote === category || assetTabs[entry.dataset.remote]?.includes(category)
      : entry.dataset.view === view;
    entry.setAttribute('aria-current', selected ? 'page' : 'false');
    if (selected && inLibrary) {
      const nav = $('navigation');
      const start = entry.getBoundingClientRect().left - nav.getBoundingClientRect().left;
      if (start < 0) nav.scrollLeft += start;
      else if (start + entry.offsetWidth > nav.clientWidth) nav.scrollLeft += start + entry.offsetWidth - nav.clientWidth;
    }
  }
  renderCards(resetGallery);
  if (view === routes.archive) loadFinal();
  if (!nonLibraryViews.includes(view) || showsPoseWear() || view === routes.studio && tray.size) ensureCatalog();
  renderSlots();
}

let posewearIndex;
let posewearPage = 0;
let posewearActive;
let posewearRows = [];
let combinedLocalRows = [];
let sortedGalleryRows = [];
const posewearSections = new Set();
const posewearSeries = new Set();
let librarySections = {};
let librarySectionInfo = {};
let batchMode = false;
const batchSelection = new Map();
const posewearStars = new Set(read('posewearStars', []));
let posewearRecent = read('posewearRecent', []);
const tray = new Map(read('posewearTray', []));
let indexedPoseWear = new Map();
const posewearPageSize = 24;

const showsPoseWear = () => [upstreamView, '收藏', '最近浏览'].includes(view);
const posewearKey = (type, row) => `${type}/${row[0]}`;
const galleryKey = ({local, remote}) => local ? 'local/' + local.image.id : posewearKey(...remote);

const desktopInspector = matchMedia('(min-width: 1100px)');
let inspectedEntry = null;
let inspectedAngle = 0;

function rememberViewed(entry) {
  if (entry.local) {
    const id = entry.local.group.id;
    recent = [id, ...recent.filter((previous) => previous !== id)].slice(0, 40);
    save('recent', recent);
  } else {
    const key = galleryKey(entry);
    posewearRecent = [key, ...posewearRecent.filter((previous) => previous !== key)].slice(0, 60);
    save('posewearRecent', posewearRecent);
  }
}

function inspectEntry(entry, index) {
  inspectedEntry = entry;
  inspectedAngle = index ?? (entry.local ? entry.local.group.images.indexOf(entry.local.image) : 0);
  const {local, remote} = entry;
  const [type, row] = remote || [];
  const spec = local ? local.group.images[inspectedAngle] : posewearSpec(type, row, inspectedAngle);
  const name = local ? local.group.name : row[1] || row[3];
  const pictures = local ? local.group.images : row[8];
  const kind = local ? libraryCategory(local.group.subcategory) : libraryCategory(routes[type]);
  $('inspector').hidden = false;
  $('inspector-name').textContent = name;
  $('inspector-preview').replaceChildren(photoPreviewLink(spec.url, spec.thumb, name));
  $('inspector-angles').hidden = pictures.length < 2;
  $('inspector-angles').replaceChildren(...(pictures.length < 2 ? [] : pictures.map((picture, i) => {
    const label = local ? picture.character_view || picture.angle || picture.name : picture[0];
    const control = button('', () => {
      inspectEntry(entry, i);
      $('inspector-angles').children[i].focus();
    }, {'aria-pressed': i === inspectedAngle});
    if (pictures.length <= 8) control.append(photo(local ? picture.thumb : posewearThumbnail(row, i), ''));
    control.append(element('span', label || `视图 ${i + 1}`));
    return control;
  })));
  const meta = [['分类', kind], ['子目录', local ? local.group.section : row[2]],
    ['文件', spec.id.split('/').at(-1)], ['同组图片', `${pictures.length} 张`]];
  $('inspector-meta').replaceChildren(...meta.filter(([, value]) => value).flatMap(([label, value]) =>
    [element('dt', label), element('dd', value)]));
  const key = galleryKey(entry);
  for (const card of document.querySelectorAll('[data-gallery-key]')) {
    if (card.dataset.galleryKey === key) card.setAttribute('aria-current', 'true');
    else card.removeAttribute('aria-current');
  }
  syncInspectorActions();
}

function syncInspectorActions() {
  if (!inspectedEntry || $('inspector').hidden) return;
  const {local, remote} = inspectedEntry;
  const key = galleryKey(inspectedEntry);
  const image = local?.group.images[inspectedAngle];
  const starred = local ? favorites.has(local.group.id) : posewearStars.has(key);
  const picked = local ? selectedImages.has(image.id) : tray.get(key) === remote[1][8][inspectedAngle][3];
  $('inspector-star').textContent = starred ? '已收藏' : '收藏';
  $('inspector-star').setAttribute('aria-pressed', starred);
  $('inspector-pick').textContent = picked ? '移出组合' : '加入组合';
  $('inspector-pick').hidden = !!image?.character_view && image.character_view !== '正脸';
}

function syncInspectorPage(entries) {
  if (!desktopInspector.matches || batchMode || !entries.length) {
    $('inspector').hidden = true;
    inspectedEntry = null;
    document.querySelector('[data-gallery-key][aria-current]')?.removeAttribute('aria-current');
    return;
  }
  const selected = inspectedEntry && entries.find((entry) => galleryKey(entry) === galleryKey(inspectedEntry));
  const count = selected && (selected.local?.group.images || selected.remote[1][8]).length;
  inspectEntry(selected || entries[0], selected && inspectedAngle < count ? inspectedAngle : undefined);
}

desktopInspector.addEventListener('change', () => {
  if (showsPoseWear()) syncInspectorPage(sortedGalleryRows.slice(posewearPage * posewearPageSize, (posewearPage + 1) * posewearPageSize));
  else syncInspectorPage(nonLibraryViews.includes(view) ? [] : displayed.map((local) => ({local})));
});
$('inspector-detail').onclick = () => {
  const {local, remote} = inspectedEntry;
  if (local) openDetail(local.group, local.group.images[inspectedAngle]);
  else openPoseWearDetail(...remote, inspectedAngle);
};
$('inspector-star').onclick = () => {
  const {local, remote} = inspectedEntry;
  if (local) {
    favorite(local.group);
    renderCards();
  } else togglePoseWearStar(...remote);
};
$('inspector-pick').onclick = () => {
  const {local, remote} = inspectedEntry;
  if (local) {
    const spec = {...local.group.images[inspectedAngle], group: local.group};
    if (!waitingFor && selectedImages.has(spec.id)) removeReference(spec.id);
    else setPick(local.group.category, spec);
    if (waitingFor === local.group.category) openStudio();
  } else if (waitingFor === posewearSpec(...remote, inspectedAngle).group.category) {
    openStudioWithPoseWear(...remote, inspectedAngle);
  } else toggleTray(...remote, inspectedAngle);
};

function galleryOpen(label, entry, showDetail) {
  const key = galleryKey(entry);
  const selecting = batchMode && showsPoseWear();
  return button('', (event) => {
    if (!selecting) {
      if (!desktopInspector.matches) return showDetail();
      rememberViewed(entry);
      inspectEntry(entry);
      return;
    }
    if (!batchSelection.delete(key)) batchSelection.set(key, entry);
    event.currentTarget.setAttribute('aria-pressed', batchSelection.has(key));
    syncBatchActions();
  }, {class: 'card-open', 'data-gallery-key': key, 'aria-label': (selecting ? '选择' : '查看') + label,
    ...(selecting ? {'aria-pressed': batchSelection.has(key)} : {})});
}

function syncBatchActions() {
  $('batch-bar').hidden = !batchMode;
  $('batch-count').textContent = `本页已选 ${batchSelection.size} 项`;
  const hasSideView = [...batchSelection.values()].some(({local}) => local?.image.character_view && local.image.character_view !== '正脸');
  $('batch-add').disabled = !batchSelection.size || hasSideView;
  $('batch-add').title = hasSideView ? '人物身份参考需选择正脸' : '';
  $('batch-mark').disabled = !batchSelection.size;
}

function filterChips(container, values, current, select) {
  const counts = new Map();
  for (const value of values.filter(Boolean)) counts.set(value, (counts.get(value) || 0) + 1);
  for (const value of current) if (!counts.has(value)) counts.set(value, 0);
  container.replaceChildren(...['', ...counts.keys()].map((value) => button(value ? `${value} ${counts.get(value)}` : '全部', () => select(value),
    {'data-value': value, 'aria-pressed': value ? current.has(value) : !current.size})));
  return counts.size;
}

function renderSectionShortcuts(category, rows, locals) {
  const bar = $('section-shortcuts');
  bar.hidden = !category;
  if (!category) return;
  const focused = bar.contains(document.activeElement) ? document.activeElement.dataset.value : undefined;
  filterChips(bar, [...rows.map(([, row]) => row[2]), ...locals.map(({group}) => group.section)], posewearSections, (section) => {
    if (!section) posewearSections.clear();
    else if (!posewearSections.delete(section)) posewearSections.add(section);
    posewearPage = 0;
    renderPoseWear();
  });
  if (focused !== undefined) [...bar.children].find((control) => control.dataset.value === focused)?.focus({preventScroll: true});
}

function renderPoseWear(reset = false) {
  if (!showsPoseWear() || !posewearIndex) return;
  const category = $('posewear-category').value;
  const lists = Object.entries(posewearIndex).filter(([type]) =>
    !category || type === category || assetTabs[category]?.includes(type));
  if (reset) {
    posewearSections.clear();
    posewearSeries.clear();
    batchSelection.clear();
  }
  let rows = lists.flatMap(([type, entries]) => entries.map((row) => [type, row]));
  if (view === '收藏') rows = rows.filter(([type, row]) => posewearStars.has(posewearKey(type, row)));
  if (view === '最近浏览') rows = rows.filter(([type, row]) => posewearRecent.includes(posewearKey(type, row)))
    .sort((a, b) => posewearRecent.indexOf(posewearKey(...a)) - posewearRecent.indexOf(posewearKey(...b)));
  const query = $('posewear-query').value.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const conditions = selectedPhotoConditions();
  if (query.length || conditions.length) {
    rows = rows.filter(([, row]) => {
      let label = remoteSearchLabels.get(row);
      if (label === undefined) {
        const [id, title, facet, code, style] = row;
        label = `${id} ${title} ${facet} ${code} ${style} ${row[6]} ${row[7]}`.toLowerCase();
        remoteSearchLabels.set(row, label);
      }
      if (!query.every((word) => label.includes(word))) return false;
      if (!conditions.length) return true;
      return row[8].some(([zh, en]) => {
        const description = label + ' ' + (zh + ' ' + en).toLowerCase();
        return conditions.every((condition) => condition.test(description));
      });
    });
  }
  combinedLocalRows = matching(routes[category] || view, query, true);
  if (view === upstreamView) {
    const displayedPaths = new Set(rows.flatMap(([, row]) => row[8].map((photo) => photo[2])));
    combinedLocalRows = combinedLocalRows.filter(({group}) => !group.images.some((image) => displayedPaths.has(image.id)));
  }
  const sectioned = category === 'posture' || category === 'costume';
  const section = $('posewear-section');
  section.hidden = !sectioned;
  if (sectioned) showFolderSelection(section, '子目录', posewearSections);
  renderSectionShortcuts(sectioned ? category : '', rows, combinedLocalRows);
  rows = rows.filter(([, row]) => !sectioned || !posewearSections.size || posewearSections.has(row[2]));
  combinedLocalRows = combinedLocalRows.filter(({group}) => !sectioned || !posewearSections.size || posewearSections.has(group.section));
  const selectSeries = (value) => {
    if (!value) posewearSeries.clear();
    else if (!posewearSeries.delete(value)) posewearSeries.add(value);
    posewearPage = 0;
    renderPoseWear();
  };
  $('more-filters').hidden = category !== 'posture' || !(posewearSeries.size || rows.some(([, row]) => row[10]));
  $('posewear-facets').hidden = $('more-filters').hidden || $('more-filters').getAttribute('aria-expanded') !== 'true'
    || !filterChips($('posewear-facets'), rows.map(([, row]) => row[10]), posewearSeries, selectSeries);
  if (category === 'posture' && posewearSeries.size) combinedLocalRows = [];
  rows = rows.filter(([, row]) => category !== 'posture' || !posewearSeries.size || posewearSeries.has(row[10]));
  if (query.length === 1) {
    const exact = rows.filter(([, row]) => [row[0], row[3]].some((code) => code.toLowerCase() === query[0]));
    if (exact.length) rows = exact;
  }
  posewearRows = rows;
  const mixedRows = rows.flatMap((remote, index) => combinedLocalRows[index] ? [{local: combinedLocalRows[index]}, {remote}] : [{remote}]);
  mixedRows.push(...combinedLocalRows.slice(rows.length).map((local) => ({local})));
  sortedGalleryRows = sortGallery(mixedRows);
  if (view === upstreamView) $('section-title').textContent = waitingFor ? `为组合选择${libraryCategory(waitingFor)}` : routes[category] || routes.all;
  renderGalleryPage();
}

function renderGalleryPage() {
  const pages = Math.ceil(sortedGalleryRows.length / posewearPageSize);
  posewearPage = Math.max(0, Math.min(posewearPage, pages - 1));
  const page = sortedGalleryRows.slice(posewearPage * posewearPageSize, (posewearPage + 1) * posewearPageSize);
  const visible = new Set(page.map(galleryKey));
  for (const key of batchSelection.keys()) if (!visible.has(key)) batchSelection.delete(key);
  $('posewear-items').replaceChildren(...page.map(({local, remote}) => {
    if (local) return localCard(local);
    const [type, row] = remote;
    const [id, title, facet, code, style, angles] = row;
    const key = posewearKey(type, row);
    const card = element('article', '', {class: 'card posewear-card'});
    const open = galleryOpen(title || code, {remote}, () => openPoseWearDetail(type, row));
    const summary = [routes[type], facet, style, code, angles ? `${angles} 个角度` : ''].filter(Boolean).join(' / ');
    const thumb = posewearThumbnail(row);
    const info = element('span', '', {class: 'card-info'});
    open.append(photo(thumb, ''));
    info.append(element('strong', title || code), element('span', summary));
    open.append(info);
    const star = button(posewearStars.has(key) ? '♥' : '♡', () => togglePoseWearStar(type, row), {class: 'star', 'aria-label': '收藏', 'aria-pressed': posewearStars.has(key)});
    const add = button(tray.has(key) ? '✓' : '+', () => {
      const spec = posewearSpec(type, row, 0);
      if (waitingFor === spec.group.category) {
        openStudioWithPoseWear(type, row, 0);
      } else toggleTray(type, row, Math.max(0, row[8].findIndex((photo) => photo[3] === tray.get(key))));
    }, {class: 'star add', 'aria-label': '加入组合', 'aria-pressed': tray.has(key)});
    star.hidden = add.hidden = batchMode;
    card.append(open, star, add);
    return card;
  }));
  $('count').textContent = `${sortedGalleryRows.length} 项`;
  $('posewear-page').textContent = pages ? `第 ${posewearPage + 1} / ${pages} 页` : '没有匹配素材';
  $('posewear-prev').disabled = posewearPage === 0;
  $('posewear-next').disabled = posewearPage + 1 >= pages;
  $('posewear-random').disabled = !sortedGalleryRows.length;
  $('clear-gallery-filters').hidden = !!pages || !($('posewear-query').value.trim() || posewearSections.size || posewearSeries.size || selectedPhotoConditions().length);
  syncBatchActions();
  syncInspectorPage(page);
}

function togglePoseWearStar(type, row) {
  const key = posewearKey(type, row);
  if (!posewearStars.delete(key)) posewearStars.add(key);
  save('posewearStars', [...posewearStars]);
  renderPoseWear();
  syncPoseWearActions();
}

function toggleTray(type, row, angle) {
  const key = posewearKey(type, row);
  if (tray.get(key) === row[8][angle][3]) {
    removeReference(row[8][angle][2]);
    renderPoseWear();
    syncPoseWearActions();
    return;
  }
  selectPoseWearReference(type, row, angle);
  save('posewearTray', [...tray]);
  renderSlots();
  renderPoseWear();
  syncPoseWearActions();
}

function selectPoseWearReference(type, row, angle) {
  const spec = posewearSpec(type, row, angle);
  const key = posewearKey(type, row);
  tray.delete(key);
  tray.set(key, row[8][angle][3]);
  rememberSelection(spec.id);
}

function openStudioWithPoseWear(type, row, angle) {
  selectPoseWearReference(type, row, angle);
  save('posewearTray', [...tray]);
  $('posewear-detail').close();
  openStudio();
}

function trayEntries() {
  return [...tray].flatMap(([key, angle]) => {
    if (key.startsWith('local/')) {
      const ref = references.get(key.slice(6));
      return ref ? [[key, {...ref.image, group: ref.group}]] : [];
    }
    const entry = indexedPoseWear.get(key);
    const index = entry?.[1][8].findIndex((photo) => photo[3] === angle);
    return entry && index >= 0 ? [[key, posewearSpec(...entry, index)]] : [];
  });
}

function posewearThumbnail(row, angle = 0) {
  return `/thumb/${encodeURI(row[8][angle][2])}`;
}

function posewearPrompt(language, row = posewearActive.row, angleIndex = posewearActive.angle) {
  const angle = row[8][angleIndex];
  const english = language === 'en';
  return [row[english ? 7 : 6], angle[english ? 1 : 0]].filter(Boolean).join(english ? ', ' : '，');
}

function showPoseWearPrompt() {
  const language = $('posewear-language').value;
  $('posewear-prompt').textContent = posewearActive.type === 'portrait' ? rules.人脸[Number(language === 'en')] : posewearPrompt(language);
}

function showPoseWearImage() {
  const {row, angle} = posewearActive;
  const [label, , path] = row[8][angle];
  const image = $('posewear-image');
  image.alt = [row[1], label].filter(Boolean).join(' / ');
  $('posewear-image-status').hidden = false;
  $('posewear-image-status').textContent = '正在加载图片…';
  const original = `/image/${encodeURI(path)}`;
  showPhotoPreview(image, original, posewearThumbnail(row, angle), image.alt);
  if (image.complete && image.naturalWidth) $('posewear-image-status').hidden = true;
  $('posewear-download').href = original;
  $('posewear-download').download = path.split('/').at(-1);
  $('posewear-delete-message').hidden = true;
  [...$('posewear-angle-field').children].forEach((control, index) => control.setAttribute('aria-pressed', index === angle));
  showPoseWearPrompt();
  syncPoseWearActions();
}

function openPoseWearDetail(type, row, angle = 0) {
  posewearActive = {type, row, angle};
  rememberViewed({remote: [type, row]});
  $('posewear-title').textContent = row[1];
  $('posewear-image-source').textContent = type === 'portrait' ? '本机参考图 / @agi_aibusi / CC0' : '本机参考图 / @giaaibusi';
  $('posewear-angle-field').hidden = row[8].length < 2;
  $('posewear-angle-field').replaceChildren(...row[8].map(([name], index) => button(name || `角度 ${index + 1}`, () => {
    posewearActive.angle = index;
    showPoseWearImage();
  })));
  showPoseWearImage();
  if (!$('posewear-detail').open) $('posewear-detail').showModal();
}

function syncPoseWearActions() {
  if (!posewearActive) return;
  const {type, row, angle} = posewearActive;
  const key = posewearKey(type, row);
  const selected = tray.get(key) === row[8][angle][3];
  $('star-posewear').setAttribute('aria-pressed', posewearStars.has(key));
  $('star-posewear').textContent = posewearStars.has(key) ? '已收藏' : '收藏';
  $('tray-posewear').setAttribute('aria-pressed', selected);
  $('tray-posewear').textContent = selected ? '已加入组合' : tray.has(key) ? '使用这个角度' : '加入组合';
}

function movePoseWear(offset) {
  const current = posewearRows.findIndex(([type, row]) => type === posewearActive.type && row === posewearActive.row);
  if (current !== -1) openPoseWearDetail(...posewearRows[(current + offset + posewearRows.length) % posewearRows.length]);
}

$('posewear-image').onload = () => { $('posewear-image-status').hidden = true; };
$('posewear-image').onerror = () => { $('posewear-image-status').textContent = '无法读取本机图片。'; };
$('posewear-language').onchange = showPoseWearPrompt;
$('copy-posewear').onclick = () => copy($('posewear-prompt').textContent);
$('star-posewear').onclick = () => togglePoseWearStar(posewearActive.type, posewearActive.row);
$('tray-posewear').onclick = () => toggleTray(posewearActive.type, posewearActive.row, posewearActive.angle);
$('posewear-detail-prev').onclick = () => movePoseWear(-1);
$('posewear-detail-next').onclick = () => movePoseWear(1);
function posewearSpec(type, row, angle) {
  const name = row[1];
  const id = row[8][angle][2];
  const category = type === 'portrait' ? '人脸' : type === 'costume' ? '服饰' : '整图参考';
  const group = {id: posewearKey(type, row), name, category, subcategory: routes[type]};
  if (type === 'portrait') group.images = row[8].map(([angleLabel, , id]) => ({id, angleLabel}));
  const url = `/image/${encodeURI(id)}`;
  return {id, group, name, zh: posewearPrompt('zh', row, angle), en: posewearPrompt('en', row, angle), url,
    thumb: posewearThumbnail(row, angle), angleLabel: row[8][angle][0], cover: angle === 0,
    season: category === '服饰' ? row[2] : ''};
}

$('pick-posewear').onclick = () => {
  const {type, row, angle} = posewearActive;
  openStudioWithPoseWear(type, row, angle);
};

$('posewear-category').onchange = () => {
  const category = $('posewear-category').value;
  if (view === upstreamView) location.hash = category ? 'posewear/' + category : 'posewear';
  else {
    posewearPage = 0;
    $('photo-conditions').hidden = !['', 'posture', 'mood'].includes(category);
    resetPhotoConditions();
    renderPoseWear(true);
  }
};
$('posewear-section').onclick = () => {
  const kind = $('posewear-category').value === 'posture' ? '姿势' : '服饰';
  openFolderPicker({name: kind + '子目录', button: $('posewear-section'), label: '子目录',
    selection: posewearSections, paths: librarySections[kind] || [],
    info: librarySectionInfo[kind],
    apply: () => { posewearPage = 0; renderPoseWear(); }});
};
$('clear-gallery-filters').onclick = () => {
  $('posewear-query').value = '';
  resetPhotoConditions();
  posewearPage = 0;
  renderPoseWear(true);
  $('posewear-query').focus();
};
$('posewear-query').oninput = () => { posewearPage = 0; renderPoseWear(); };
$('more-filters').onclick = () => {
  $('more-filters').setAttribute('aria-expanded', $('more-filters').getAttribute('aria-expanded') !== 'true');
  renderPoseWear();
};
$('posewear-random').onclick = () => {
  const index = Math.floor(Math.random() * (posewearRows.length + combinedLocalRows.length));
  const local = combinedLocalRows[index];
  if (local) openDetail(local.group, local.image);
  else if (posewearRows.length) openPoseWearDetail(...posewearRows[index - combinedLocalRows.length]);
};
$('batch-mode').onclick = () => {
  batchMode = !batchMode;
  batchSelection.clear();
  $('batch-mode').setAttribute('aria-pressed', batchMode);
  renderPoseWear();
};
$('batch-add').onclick = () => {
  for (const [key, {local, remote}] of batchSelection) {
    if (local) {
      tray.delete(key);
      tray.set(key, 0);
      rememberSelection(local.image.id);
    } else {
      const previous = remote[1][8].findIndex((photo) => photo[3] === tray.get(key));
      selectPoseWearReference(...remote, Math.max(0, previous));
    }
  }
  save('posewearTray', [...tray]);
  renderSlots();
  $('batch-mode').click();
};
$('batch-mark').onclick = () => {
  for (const [key, {local}] of batchSelection) {
    if (local) favorites.add(local.group.id);
    else posewearStars.add(key);
  }
  save('favorites', [...favorites]);
  save('posewearStars', [...posewearStars]);
  $('batch-mode').click();
};
$('posewear-prev').onclick = () => { posewearPage -= 1; renderGalleryPage(); $('section-title').scrollIntoView(); };
$('posewear-next').onclick = () => { posewearPage += 1; renderGalleryPage(); $('section-title').scrollIntoView(); };

function syncFavorite() {
  const selected = favorites.has(active.id);
  $('detail-favorite').textContent = selected ? '已收藏' : '收藏';
  $('detail-favorite').setAttribute('aria-pressed', selected);
}

function showDetailPrompt() {
  const language = $('detail-language').value;
  $('detail-prompt').textContent = active.category === '人脸'
    ? rules.人脸[Number(language === 'en')] : promptFor(active, active.images[angle], language);
}

function syncDetail() {
  const image = active.images[angle];
  const visible = active.images;
  $('detail-title').textContent = active.name;
  showPhotoPreview($('detail-image'), image.url, image.thumb, image.name);
  $('detail-delete-message').hidden = true;
  $('detail-label').textContent = `${image.character_view ? '人物资产' : libraryCategory(active.subcategory)} / ${image.name} / ${visible.indexOf(image) + 1} / ${visible.length}${image.inferred ? ' / 推演角度' : image.auxiliary ? ' / 素材来源为 AI 辅助角度' : ''}`;
  $('description').textContent = image.description;
  $('description').hidden = !image.description;
  $('detail-source').hidden = !image.source;
  if (image.source) {
    const author = sourceAuthors[new URL(image.source, location.origin).hostname];
    $('detail-source').textContent = author || '已登记素材来源';
  }
  showDetailPrompt();
  $('download').href = image.url;
  $('download').download = image.id.split('/').at(-1);
  $('prev').disabled = $('next').disabled = visible.length < 2;
  $('pick').textContent = selectedImages.has(image.id) ? '已在组合中' : '加入组合';
  $('pick').hidden = !!image.character_view && image.character_view !== '正脸';
  syncFavorite();
  $('angles').replaceChildren(...(visible.length < 2 ? [] : visible.map((entry) => {
    const index = active.images.indexOf(entry);
    const control = button('', () => {
      angle = index;
      syncDetail();
      $('angles').children[visible.indexOf(entry)].focus();
    }, {'aria-label': entry.name, 'aria-pressed': index === angle});
    control.append(photo(entry.thumb, ''));
    if (active.category === '人脸') {
      control.classList.add('portrait-angle');
      control.append(element('span', entry.name));
    }
    return control;
  })));
}

function openDetail(group, image) {
  active = group;
  angle = group.images.indexOf(image);
  rememberViewed({local: {group, image}});
  syncDetail();
  if (!$('detail').open) $('detail').showModal();
}

function turn(offset) {
  const visible = active.images;
  const current = visible.indexOf(active.images[angle]);
  angle = active.images.indexOf(visible[(current + offset + visible.length) % visible.length]);
  syncDetail();
}

function materialText(spec, language) {
  return withoutGenerationLabel(spec[language] || spec.zh || spec.description || '');
}

function personViews(spec) {
  return (spec.group?.images || []).filter((image) => image.id !== spec.id);
}

function withPersonViews(entries) {
  return entries.flatMap((entry) => {
    const [role, spec] = entry;
    return role === '人脸' ? [entry, ...personViews(spec).map((view) => [role, {...view, group: spec.group, auxiliaryIdentity: true}])]
      : [entry];
  });
}

const referenceAngle = (spec) => spec.character_view || spec.angleLabel || spec.angle || (spec.group ? spec.name : '') || '';
function rememberSelection(key) {
  selectionOrder.delete(key);
  selectionOrder.add(key);
}

function compositionEntries() {
  const entries = new Map();
  for (const [role, spec] of picks) entries.set(spec.id || spec.file, [role, spec]);
  for (const [, spec] of trayEntries()) {
    if (!entries.has(spec.id)) entries.set(spec.id, [spec.group.category, spec]);
  }
  for (const key of selectionOrder) {
    const entry = entries.get(key);
    if (!entry) continue;
    entries.delete(key);
    entries.set(key, entry);
  }
  return [...entries.values()];
}

function studioEntries(entries = compositionEntries()) {
  const mode = $('mode').value;
  if (mode === 'compose') {
    const face = entries.findLast(([role]) => role === '人脸');
    const mood = entries.findLast(([role]) => role === '氛围感');
    return entries.filter((entry) => (entry[0] !== '人脸' || entry === face) && (entry[0] !== '氛围感' || entry === mood))
      .sort((a, b) => categories.indexOf(a[0]) - categories.indexOf(b[0]));
  }
  const base = entries.findLast(([role, spec]) => role === '整图参考' && (!spec.group || spec.group.subcategory === '整图参考'))
    || entries.findLast(([role]) => role === '氛围感');
  const hasPhotoBase = !!base;
  const relevant = ['整图参考', '人脸', ...(mode === 'tryon' ? ['服饰'] : [])];
  if (mode === 'face' && !hasPhotoBase) relevant.shift();
  if (mode === 'tryon' && !hasPhotoBase) relevant.push(relevant.shift());
  return relevant.map((role) => (role === '整图参考' && base) || entries.findLast(([category]) => category === role)).filter(Boolean);
}

const realCameraPrompt = {
  zh: `真实相机摄影风格与氛围要求
本预设用于成像质感和氛围。当前创作用途锁定的内容、本次指定的摄影条件和各用途参考优先。以下摄影建议用于其余部分。
创作一张具有真实生活气息、自然氛围感与高级摄影审美的人像照片。画面必须呈现真实相机拍摄的质感，避免数字渲染效果。
采用专业全画幅相机摄影风格，模拟 Sony A7 IV 搭配 50mm f/1.8 定焦镜头的成像特征。根据人物姿势和场景选择自然合理的拍摄距离、机位和景深，人物面部清晰，背景柔和虚化，保留真实的空间纵深。
光线：优先使用窗边自然光、午后柔和阳光或傍晚暖色环境光。光线具有明确而自然的方向，面部明暗过渡柔和，头发和衣物呈现细腻的光影层次。允许轻微逆光、环境反射和自然阴影，避免均匀到失去立体感的人工补光。
色彩：采用自然、克制的电影感调色。整体色彩柔和通透，肤色真实，白平衡略带温暖，阴影保留细节，亮部不过曝。允许轻微胶片颗粒、柔和高光与自然色彩偏移，但不使用夸张滤镜。
人物：严格保持人脸参考图中的五官比例、脸型和个人辨识特征，不擅自美化成另一张脸。皮肤保留自然毛孔、细小纹理和真实光泽，不进行过度磨皮。头发具有自然发丝、细微凌乱感和真实垂坠效果。服饰呈现真实材质、织物纹理、自然褶皱与重力效果。
构图：采用具有审美感的真实人像摄影构图，不必刻意追求完全对称。人物姿态自然放松，肢体动作符合人体结构，镜头角度具有现场拍摄感。场景与人物协调，背景包含适量生活细节，避免空洞、刻板的影棚摆拍效果。
最终效果：如同摄影师在真实环境中捕捉的一张高质量人像照片，具有自然光影、空间层次、真实肤质、细腻色彩和令人舒适的氛围感。照片精致但不过度修饰，具有真实、自然、耐看的摄影质感。
避免：AI 塑料皮肤、过度磨皮、CG 渲染感、假人感、过度锐化、HDR 过强、背景虚化不自然、人物悬浮、五官改变、肢体畸形、手指异常、衣物材质失真、过度对称、僵硬摆拍、强烈美颜滤镜、过曝、虚假光影。`,
  en: `Real-camera portrait style and atmosphere
Apply this preset to image texture and atmosphere. Follow the selected mode's locked details, explicit photographic directions, and references for their assigned roles before applying these defaults.
Create a refined portrait with a lived-in, natural atmosphere and authentic photographic rendering.
Emulate a professional full-frame Sony A7 IV with a 50mm f/1.8 prime. Use a believable camera distance, position and depth of field for the pose and setting. Keep the person's face sharp, with soft background separation and real spatial depth.
Lighting: Prefer natural window light, gentle afternoon sunlight or warm evening ambience. Give the light a clear, natural direction and soft transitions across the face, with subtle shading in the hair and clothing. Slight backlight, environmental reflections and natural shadows are welcome. Avoid flat, even fill.
Color: Use a restrained cinematic grade with soft, clear colors, realistic skin tones, slightly warm white balance, detailed shadows and controlled highlights. Subtle film grain, gentle highlight roll-off and natural color shifts are welcome. Avoid exaggerated filters.
Subject: Preserve the facial proportions, face shape and recognizable features of the identity reference. Retain natural pores, fine skin texture and believable sheen. Show individual hairs, subtle flyaways and natural drape. Render fabric weave, folds and the effect of gravity accurately.
Composition: Use thoughtful, natural portrait framing without forcing symmetry. Give the subject a relaxed, anatomically plausible pose and a believable on-location camera angle. Add enough everyday background detail to make the setting lived-in.
Final image: A polished but lightly edited portrait with natural light and shadows, convincing depth, real skin texture, subtle color and a comfortable atmosphere.
Avoid plastic or over-smoothed skin, CGI or mannequin-like rendering, oversharpening, excessive HDR, artificial blur, floating subjects, altered facial features, distorted limbs or fingers, unrealistic fabrics, excessive symmetry, stiff posing, heavy beauty filters, blown highlights and implausible lighting.`,
};

function compositionPrompt(selected, textOnly = [], withOriginal = false) {
  const language = $('studio-language').value;
  const en = language === 'en';
  const mode = $('mode').value;
  const mood = mode === 'compose' ? $('studio-mood').value.trim() : '';
  const names = {服饰: 'Outfit', 整图参考: 'Full-image reference', 氛围感: 'Atmosphere', 姿势: 'Pose'};
  const describe = ([category, spec], textReference = false) => {
    const type = spec.group?.subcategory || category;
    let label = en ? names[type] || names[category] : type;
    const title = spec.group?.name || spec.name || '';
    let detail = materialText(spec, language);
    if (category === '人脸') {
      const auxiliary = spec.auxiliaryIdentity;
      label = auxiliary ? (en ? 'Same-person auxiliary view' : '同一人物辅助视图')
        : (en ? 'Primary face reference' : '人脸主参考');
      detail = auxiliary ? '' : [en ? 'Use this person’s facial identity.' : '以这张图确定人物身份。', detail].filter(Boolean).join(' ');
    } else if (mode !== 'compose' && (category === '氛围感' || (category === '整图参考' && !isPose(spec)))) {
      label = en ? 'Base photo' : '整图底图';
      detail = '';
    } else if (category === '氛围感' && mood) {
      detail = [detail, mood].filter(Boolean).join(' ');
    }
    const angle = referenceAngle(spec);
    const heading = [label, title, angle && angle !== title ? angle : ''].filter(Boolean).join(' · ');
    const suffix = textReference ? (en ? ' (text reference)' : '（文字参考）') : '';
    return heading + suffix + (detail && detail !== title ? ' / ' + detail : '');
  };

  const prompt = selected.map((entry, index) => `${index + 1}. ${describe(entry)}`);
  if (withOriginal) {
    let number = selected.length;
    selected.forEach(([, spec], index) => {
      if (isPose(spec) && zipPoseOriginals.has(spec.id)) {
        prompt.push(en
          ? `${++number}. Paired original for pose image ${index + 1}`
          : `${++number}. 配对原照（对应第 ${index + 1} 张姿势）`);
      }
    });
  }
  prompt.push(...textOnly.map((entry) => describe(entry, true)));
  if (prompt.length && mode !== 'compose') {
    prompt.unshift(mode === 'face' ? (en ? 'Replace the face only.' : '只换脸。')
      : (en ? 'Replace the outfit only.' : '只换服饰。'));
  }
  if (mood && ![...selected, ...textOnly].some(([role]) => role === '氛围感')) {
    prompt.push(`${en ? 'Atmosphere' : '氛围感'} / ${mood}`);
  }
  if ($('studio-real-camera').checked) prompt.push(realCameraPrompt[language]);
  if ($('notes').value.trim()) prompt.push($('notes').value.trim());
  return prompt.join('\n');
}

function zipEntries(entries = studioEntries()) {
  return entries.filter(([role, spec]) => role === '人脸' || !zipExcluded.has(spec.id || spec.file));
}

function syncZipButton(entries = studioEntries()) {
  $('export-studio').disabled = exportingStudio || !zipEntries(entries).length;
}

function buildPrompt(selected = studioEntries()) {
  const entries = zipEntries(selected);
  const textOnly = selected.filter((entry) => entry[1].group && !entries.includes(entry));
  const prompt = compositionPrompt(withPersonViews(entries), textOnly, true);
  $('photo-settings').hidden = $('mode').value !== 'compose';
  $('combined').value = prompt;
  $('copy-combined').disabled = !prompt.length;
  syncZipButton(selected);
}

function renderSlots() {
  const entries = compositionEntries();
  selectedImages = new Set(entries.map(([, spec]) => spec.id).filter(Boolean));
  syncInspectorActions();
  document.querySelectorAll('[data-local-pick]').forEach(syncLocalPickButton);
  const included = studioEntries(entries);
  $('slots').replaceChildren(...categories.map((category) => {
    const references = entries.filter(([role]) => role === category);
    const section = element('section', '');
    const row = element('div', '', {class: 'slot'});
    const label = element('div', '');
    label.append(element('strong', category === '整图参考' ? '底图或姿势' : category));
    if (!references.length) label.append(element('span', '未选择'));
    const choose = button('从库中选', () => {
      waitingFor = category;
      const target = {人脸: 'posewear/portrait', 服饰: 'posewear/costume', 整图参考: 'posewear/pose'}[category]
        || Object.keys(routes).find((route) => routes[route] === category);
      location.hash = target;
    }, {'aria-label': '从库中选' + libraryCategory(category)});
    const input = element('input', '', {type: 'file', accept: 'image/*', hidden: ''});
    input.onchange = () => {
      const file = input.files[0];
      if (!file) return;
      if (!file.type.startsWith('image/') || file.size > 7 * 1024 * 1024) {
        announce('请选择 7 MB 以内的图片。');
        return;
      }
      setPick(category, {file, name: file.name, thumb: URL.createObjectURL(file)});
    };
    row.append(label, choose, button('上传', () => input.click()), input);
    section.append(row);
    for (const entry of references) {
      const [, spec] = entry;
      const name = spec.group?.name || spec.name;
      const angle = spec.angleLabel ?? (spec.group && spec.name !== name ? spec.name : '');
      const subtype = spec.group?.subcategory;
      const description = [subtype !== category ? subtype : '', spec.season, angle].filter(Boolean).join(' / ');
      const detail = element('div', '', {class: 'slot slot-reference'});
      const info = element('div', '');
      info.append(element('strong', name));
      if (description) info.append(element('span', description));
      const usable = included.includes(entry);
      const key = spec.id || spec.file;
      const usage = element('span', '', {class: 'reference-usage'});
      const syncUsage = () => {
        detail.dataset.used = usable;
        usage.textContent = '图片参考';
        if (!usable) usage.textContent = '当前用途未使用';
        else if (zipExcluded.has(key)) usage.textContent = spec.group ? '仅文字参考' : '不随 ZIP 导出';
      };
      syncUsage();
      info.append(usage);
      const zipCheck = element('input', '', {type: 'checkbox'});
      zipCheck.checked = usable && (category === '人脸' || !zipExcluded.has(key));
      zipCheck.disabled = !usable || category === '人脸';
      const zipLabel = element('label', '', {class: 'zip-photo-option'});
      zipLabel.append(zipCheck, category === '人脸' ? `随 ZIP 导出 ${personViews(spec).length + 1} 张人物参考` : '随 ZIP 导出');
      info.append(zipLabel);
      let originalCheck;
      if (isPose(spec)) {
        originalCheck = element('input', '', {type: 'checkbox'});
        originalCheck.checked = zipPoseOriginals.has(spec.id);
        originalCheck.disabled = !zipCheck.checked;
        originalCheck.onchange = () => {
          if (originalCheck.checked) zipPoseOriginals.add(spec.id);
          else zipPoseOriginals.delete(spec.id);
          buildPrompt(included);
        };
        const originalLabel = element('label', '', {class: 'zip-photo-option'});
        originalLabel.append(originalCheck, '随 ZIP 附带配对原照');
        info.append(originalLabel);
      }
      zipCheck.onchange = () => {
        if (zipCheck.checked) zipExcluded.delete(key);
        else zipExcluded.add(key);
        if (originalCheck) originalCheck.disabled = !zipCheck.checked;
        syncUsage();
        buildPrompt(included);
      };
      const remove = button('移除', () => removeReference(key), {'aria-label': ['移除', name, description].filter(Boolean).join(' ')});
      detail.append(photo(spec.thumb, ''), info, remove);
      section.append(detail);
    }
    return section;
  }));
  $('picked-count').textContent = entries.length;
  buildPrompt(included);
}

function syncLocalPickButton(control) {
  const selected = selectedImages.has(control.dataset.localPick);
  control.textContent = selected ? '✓' : '+';
  control.setAttribute('aria-pressed', selected);
}

function removeReference(key) {
  selectionOrder.delete(key);
  zipExcluded.delete(key);
  zipPoseOriginals.delete(key);
  for (const [role, spec] of picks) {
    if ((spec.id || spec.file) !== key) continue;
    if (spec.file) URL.revokeObjectURL(spec.thumb);
    picks.delete(role);
  }
  for (const [trayKey, spec] of trayEntries()) {
    if (spec.id === key) tray.delete(trayKey);
  }
  save('posewearTray', [...tray]);
  renderSlots();
}

function setPick(category, spec) {
  const previous = picks.get(category);
  if (previous?.file) {
    zipExcluded.delete(previous.file);
    URL.revokeObjectURL(previous.thumb);
  }
  if (previous?.file) selectionOrder.delete(previous.file);
  picks.set(category, spec);
  rememberSelection(spec.id || spec.file);
  renderSlots();
}

const reviewPages = {review: 1, trash: 1};
const reviewRequests = {review: 0, trash: 0};
const reviewFolders = new Set();
const workflowFolders = {original: new Set(), draft: new Set(), negatives: new Set()};
const archiveFolders = new Set();
const trashFolders = new Set();
const reviewMaterialSelection = new Set();
const pendingCategories = new Set();
const pendingFolders = new Set();
let visibleReviewFolders = [];
let reviewingPhoto;
const workflowPages = {original: 1, draft: 1, negatives: 1};
let workflowRequest = 0;
let countRequest = 0;
let lineageRequest = 0;
let approvalRunning = false;
const workflowStage = () => Object.keys(workflowViews).find((stage) => workflowViews[stage] === view);
const nextStep = {
  original: '保存原图和来源。查看后可以收入成图、制作或生成素材，也可以移到待清理。',
  draft: '满意的照片可直接归档，也可勾选多张批量归档。',
  negatives: '移走的照片可以在「待清理」恢复。',
};

async function updatePhoto(action, payload) {
  const response = await fetch('/api/' + action, {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload),
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error);
  return result;
}

const mediaDialog = $('media-dialog');
const mediaText = $('media-text');
const mediaStatus = $('media-status');
const mediaSelectAll = $('media-select-all');
const mediaSave = $('media-save');
const mediaViewFiles = $('media-view-files');
let mediaToken;
let mediaFolder;
let mediaItems = [];
let mediaBusy = false;

const mediaItemAvailable = (item) => item.result !== 'saved' && item.result !== 'existing';

function syncMediaControls() {
  const available = mediaItems.filter(mediaItemAvailable);
  const selected = available.filter((item) => item.box.checked);
  const allChecked = available.length > 0 && selected.length === available.length;
  mediaText.disabled = $('media-parse').disabled = mediaBusy;
  mediaSelectAll.disabled = mediaBusy || !available.length;
  mediaSelectAll.textContent = allChecked ? '取消全选' : '全选';
  mediaSave.disabled = mediaBusy || !selected.length;
  mediaSave.textContent = '下载所选到底片' + (selected.length ? `（${selected.length}）` : '');
  mediaViewFiles.hidden = available.length === mediaItems.length;
  mediaViewFiles.disabled = mediaBusy;
  for (const item of mediaItems) item.box.disabled = mediaBusy || !mediaItemAvailable(item);
}

function resetMediaResults() {
  mediaToken = undefined;
  mediaFolder = undefined;
  mediaItems = [];
  $('media-items').replaceChildren();
  $('media-results').hidden = true;
  mediaStatus.textContent = '';
}

function showMediaResult(item, index) {
  const name = element('strong', item.label, {id: `media-item-name-${index}`});
  const feedback = element('small', '', {id: `media-item-feedback-${index}`, class: 'media-item-feedback'});
  const box = element('input', '', {type: 'checkbox', 'aria-labelledby': name.id,
    'aria-describedby': feedback.id});
  const label = element('label', '', {class: 'media-choice'});
  const detail = element('span', '', {class: 'media-choice-detail'});
  const preview = item.preview ? photo(item.preview, '') : element('span', item.kind === 'video' ? '视频' : '照片', {class: 'media-choice-placeholder', 'aria-hidden': 'true'});
  detail.append(name, feedback);
  label.append(box, preview, detail);
  const row = element('li');
  row.append(label);
  box.onchange = syncMediaControls;
  return {...item, box, row, feedback};
}

$('media-open').onclick = () => mediaDialog.showModal();
mediaText.oninput = resetMediaResults;
$('media-form').onsubmit = async (event) => {
  event.preventDefault();
  const text = mediaText.value.trim();
  if (mediaBusy || !text) return;
  resetMediaResults();
  mediaBusy = true;
  syncMediaControls();
  mediaStatus.textContent = '正在解析作品…';
  try {
    const {token, title, author, platform, folder, items} = await updatePhoto('media/parse', {text});
    mediaToken = token;
    mediaFolder = folder;
    mediaItems = items.map(showMediaResult);
    $('media-work-title').textContent = title;
    $('media-author').textContent = [platform, author].filter(Boolean).join(' · ');
    $('media-folder').textContent = '保存到 ' + folder;
    $('media-items').replaceChildren(...mediaItems.map((item) => item.row));
    $('media-results').hidden = !mediaItems.length;
    mediaStatus.textContent = mediaItems.length ? `找到 ${mediaItems.length} 个文件，请勾选要下载的文件。` : '没有可下载的视频或照片。';
  } catch (error) {
    mediaStatus.textContent = error.message || '暂时无法解析作品。';
  } finally {
    mediaBusy = false;
    syncMediaControls();
  }
};

mediaSelectAll.onclick = () => {
  const available = mediaItems.filter(mediaItemAvailable);
  const checked = available.some((item) => !item.box.checked);
  for (const item of available) item.box.checked = checked;
  syncMediaControls();
};

mediaSave.onclick = async () => {
  const selected = mediaItems.filter((item) => item.box.checked && mediaItemAvailable(item));
  if (mediaBusy || !mediaToken || !selected.length) return;
  mediaBusy = true;
  syncMediaControls();
  mediaStatus.textContent = `正在保存 ${selected.length} 个文件…`;
  try {
    const {items} = await updatePhoto('media/download', {token: mediaToken, items: selected.map((item) => item.id)});
    const results = new Map(items.map((item) => [item.id, item]));
    const counts = {saved: 0, existing: 0, failed: 0};
    for (const item of selected) {
      const {status, error} = results.get(item.id) || {status: 'failed'};
      item.result = status;
      counts[status] += 1;
      if (mediaItemAvailable(item)) {
        item.feedback.textContent = '保存失败 · ' + (error || '请重试。');
      } else {
        item.feedback.textContent = status === 'saved' ? '已保存' : '已在底片';
        item.box.checked = false;
      }
      item.feedback.dataset.result = status;
    }
    const summary = `已保存 ${counts.saved} 个，已存在 ${counts.existing} 个，失败 ${counts.failed} 个。`;
    mediaStatus.textContent = summary + (counts.failed ? '失败的文件仍为勾选状态，可再次下载。' : '');
    if (!mediaDialog.open) announce(summary);
    if (counts.saved || counts.existing) {
      if (workflowStage() === 'negatives') loadWorkflow('negatives', 1);
      else loadWorkflow();
    }
  } catch (error) {
    mediaStatus.textContent = error.message || '暂时无法下载，请重试。';
    if (!mediaDialog.open) announce(mediaStatus.textContent);
  } finally {
    mediaBusy = false;
    syncMediaControls();
  }
};

mediaViewFiles.onclick = () => {
  const folders = workflowFolders.negatives;
  folders.clear();
  folders.add(mediaFolder);
  mediaDialog.close();
  workflowPages.negatives = 1;
  if (location.hash === '#negatives') loadWorkflow('negatives');
  else location.hash = 'negatives';
};

function renderApproval(scope, action, cards, items, makeCard, payloadFor, reload) {
  const tools = $(scope + '-approval');
  const entries = [];
  const label = action === 'approve' ? '入库' : '归档';
  const originatingView = view;
  let running = false;
  const count = element('span', '', {'aria-live': 'polite'});
  const select = button('全选本页', () => {
    const checked = enabled().some(({box}) => !box.checked);
    for (const {box} of enabled()) box.checked = checked;
    sync();
  });
  const submit = button('批量' + label, async () => {
    if (approvalRunning) {
      announce('正在处理上一批照片。');
      return;
    }
    const selected = enabled().filter(({box}) => box.checked);
    if (!selected.length || !confirm('确认' + label + '所选的 ' + selected.length + ' 张照片？')) return;
    approvalRunning = running = true;
    sync();
    let succeeded = 0;
    const failures = [];
    for (const {payload, name} of selected) {
      try {
        await updatePhoto(action, payload);
        succeeded++;
      } catch (error) {
        failures.push(name + '：' + (error.message || '暂时无法处理'));
      }
    }
    approvalRunning = false;
    const sameView = view === originatingView;
    if (sameView) await reload();
    if (succeeded && action === 'approve') refreshMaterial(selected[0].payload.id);
    if (succeeded && (!sameView || scope !== 'workflow')) loadWorkflow(workflowStage());
    const summary = '已' + label + ' ' + succeeded + ' 张';
    announce(failures.length ? summary + '，失败 ' + failures.length + ' 张。' + failures[0] : summary);
  }, {class: 'primary'});
  const canSelect = ({item}) => action !== 'archive' || !!archiveApproval(item);
  const ready = ({image}) => action === 'archive' || !!image.naturalWidth;
  const enabled = () => entries.filter((entry) => canSelect(entry) && ready(entry) && !entry.card.dataset.saving);
  function sync() {
    const available = enabled();
    const selected = available.filter(({box}) => box.checked).length;
    for (const entry of entries) {
      const {box, card} = entry;
      const eligible = canSelect(entry);
      box.parentElement.hidden = !eligible;
      box.disabled = running || !eligible || !ready(entry) || !!card.dataset.saving;
      if (!eligible) box.checked = false;
    }
    count.textContent = running ? '正在批量' + label + '…' : '已选 ' + selected + ' 张';
    tools.hidden = !entries.some(canSelect);
    select.textContent = selected && selected === available.length ? '取消全选' : '全选本页';
    select.disabled = running || !available.length;
    submit.disabled = running || !selected;
  }
  cards.replaceChildren(...items.map((item) => {
    const card = makeCard(item);
    const payload = payloadFor(item) || (action === 'archive' && isDraftPhoto(item) ? {id: item.id, batch: true} : null);
    if (payload) {
      const image = card.querySelector('img');
      const name = payload.name || item.name;
      const box = element('input', '', {type: 'checkbox', 'aria-label': '选择 ' + name});
      const option = element('label', '', {class: 'approval-option'});
      option.append(box, '选择');
      card.append(option);
      entries.push({box, image, payload, name, item, card});
      box.onchange = sync;
      card.addEventListener('reviewchange', sync);
      if (action === 'approve') {
        image.addEventListener('load', sync);
        image.loading = 'eager';
      }
    }
    return card;
  }));
  tools.replaceChildren(select, submit, count);
  sync();
}

const isDraftPhoto = (item) => item.id.startsWith(workflowViews.draft + '/');

function archiveApproval(item) {
  const {delete: marked, delete_review: recheck, rename} = item.record;
  if (isDraftPhoto(item) && !marked && !recheck && !rename) {
    return {id: item.id, batch: true};
  }
}

async function loadWorkflow(stage, page = workflowPages[stage], refreshCounts = true) {
  const token = stage ? ++workflowRequest : null;
  const countsToken = refreshCounts ? ++countRequest : null;
  const indicator = $('workflow-page');
  if (stage) {
    showFolderSelection($('workflow-folder-open'), '文件夹', workflowFolders[stage]);
    $('workflow-approval').hidden = true;
    $('workflow-next-step').textContent = nextStep[stage];
    indicator.textContent = '读取中…';
    $('workflow-prev').disabled = $('workflow-next').disabled = true;
  }
  const query = new URLSearchParams({stage: stage || '', page: page || 1});
  if (!refreshCounts) query.set('counts', '0');
  if (stage) {
    query.set('sort', sortOrder(workflowViews[stage]));
    for (const folder of workflowFolders[stage]) query.append('folder', folder);
  }
  try {
    const response = await fetch('/api/workflow?' + query);
    if (!response.ok) throw new Error();
    const result = await response.json();
    if (countsToken === countRequest) {
      for (const badge of $('workflow-nav').querySelectorAll('[data-count]')) {
        badge.textContent = result.counts[badge.dataset.count];
      }
    }
    if (!stage || token !== workflowRequest || workflowStage() !== stage) return;
    workflowPages[stage] = result.page;
    const total = result.total ?? result.counts[stage];
    $('count').textContent = total + (stage === 'negatives' ? ' 个文件' : ' 张');
    videoFrameObserver.disconnect();
    if (stage === 'draft') {
      renderApproval('workflow', 'archive', $('workflow-cards'), result.items,
        (item) => workflowCard(stage, item), archiveApproval, () => loadWorkflow(stage));
    } else {
      $('workflow-cards').replaceChildren(...result.items.map((item) => workflowCard(stage, item)));
    }
    if (!result.items.length) {
      const kind = stage === 'negatives' ? '文件' : '照片';
      $('workflow-cards').textContent = total ? `本页没有可显示的${kind}。` : `没有匹配的${kind}。`;
    }
    indicator.textContent = total ? '第 ' + result.page + ' / ' + result.pages + ' 页' : '';
    $('workflow-prev').disabled = result.page <= 1;
    $('workflow-next').disabled = result.page >= result.pages;
  } catch {
    if (stage && token === workflowRequest && workflowStage() === stage) indicator.textContent = stage === 'negatives' ? '暂时无法读取底片。' : '暂时无法读取照片。';
    else if (!stage && countsToken === countRequest) {
      for (const badge of $('workflow-nav').querySelectorAll('[data-count]')) badge.textContent = '—';
    }
  }
}

$('workflow-prev').onclick = () => loadWorkflow(workflowStage(), workflowPages[workflowStage()] - 1, false);
$('workflow-next').onclick = () => loadWorkflow(workflowStage(), workflowPages[workflowStage()] + 1, false);

async function showLineage(id) {
  const token = ++lineageRequest;
  const dialog = $('lineage-dialog');
  const content = $('lineage-content');
  content.textContent = '正在读取来历…';
  if (!dialog.open) dialog.showModal();
  try {
    const response = await fetch('/api/lineage?' + new URLSearchParams({id}));
    if (!response.ok) throw new Error();
    const {source, paired_original: paired, originals, derivatives} = await response.json();
    if (token !== lineageRequest) return;
    content.replaceChildren();
    const visiblePair = paired?.url;
    if (visiblePair) {
      content.append(element('h3', '配对原照 · 勾选后随生图组合 ZIP 导出'),
        element('a', paired.name, {href: paired.url, target: '_blank', rel: 'noreferrer'}), element('p', paired.id));
    }
    if (source) {
      const paragraph = element('p', '记录来源 · ');
      paragraph.append(/^https?:\/\//.test(source)
        ? element('a', '原图页', {href: source, target: '_blank', rel: 'noreferrer'}) : source);
      content.append(paragraph);
    }
    for (const [title, items] of [['来源链', originals], ['衍生照片与素材', derivatives]]) {
      const visible = items.filter((item) => item.id !== paired?.id);
      if (!visible.length) continue;
      const list = element('ul');
      for (const item of visible) {
        const row = element('li');
        const unavailable = items === originals && visiblePair ? '（历史路径已失效）' : '（文件缺失）';
        row.append(item.url ? element('a', item.name || item.id, {href: item.url, target: '_blank', rel: 'noreferrer'}) : element('span', item.id + unavailable));
        if (item.name) row.append(element('small', ' · ' + item.id));
        list.append(row);
      }
      content.append(element('h3', title), list);
    }
    if (!content.childElementCount) content.textContent = '暂无关联的原图或衍生素材。';
  } catch {
    if (token === lineageRequest) content.textContent = '暂时无法读取照片来历。';
  }
}

async function archiveWorkflowPhoto(control, item, done = () => {}, error = announce, reviewChanges, batch = false) {
  control.disabled = true;
  try {
    if (reviewChanges) await updatePhoto('review', reviewChanges);
    await updatePhoto('archive', {id: item.id, ...(batch ? {batch} : {})});
    announce('已归档到成图');
    done();
    loadWorkflow(workflowStage());
  } catch (failure) {
    error(failure.message || '暂时无法移动照片。');
  } finally {
    control.disabled = false;
  }
}

function workflowCard(stage, item) {
  if (stage === 'negatives' && item.kind === 'video') return videoCard(item);
  if (stage === 'draft') {
    const card = reviewListCard('draft', item);
    card.append(button('制作素材', () => openImport('derive', item)));
    return card;
  }
  const card = archiveCard(item.url, item.name, stage !== 'negatives');
  if (stage === 'negatives') {
    const group = item.id.split('/').slice(1, -1).join(' / ');
    if (group) card.append(element('span', group));
    const remove = button('移到待清理', () => reviewMutation(remove, 'trash', item, () => {
      if (workflowStage() === stage) loadWorkflow(stage);
    }));
    card.append(remove);
    return card;
  }
  if (item.source) card.append(element('span', '来源 · ' + item.source));
  if (stage === 'original') {
    const next = button('收入成图', () => archiveWorkflowPhoto(next, item));
    const remove = button('移到待清理', () => reviewMutation(remove, 'trash', item, () => loadWorkflow(stage)));
    card.append(next, remove);
  }
  card.append(button('制作素材', () => openImport('derive', item)), button('加入生图组合', () => {
    $('mode').value = 'compose';
    setPick('整图参考', item);
    openStudio();
  }));
  return card;
}

const videoDialog = $('video-preview');
const videoPlayer = $('video-preview-player');
const videoStatus = $('video-preview-status');
const videoFrameObserver = new IntersectionObserver((entries) => {
  for (const {target, isIntersecting} of entries) {
    if (!isIntersecting) continue;
    videoFrameObserver.unobserve(target);
    target.src = target.dataset.source;
  }
}, {rootMargin: '120px'});

function videoFrame(source) {
  const frame = element('video', '', {class: 'video-card-media', preload: 'metadata', playsinline: '',
    tabindex: '-1', 'aria-hidden': 'true', 'data-source': source + '#t=0.1'});
  frame.muted = true;
  frame.onerror = () => { frame.hidden = true; };
  videoFrameObserver.observe(frame);
  return frame;
}

function videoCard(item) {
  const name = item.title || item.name;
  const card = element('article', '', {class: 'card archive-card video-card'});
  const open = button('', () => {
    $('video-preview-title').textContent = name;
    const download = $('video-preview-download');
    download.href = item.url;
    download.download = item.name;
    videoStatus.hidden = true;
    if (item.poster) videoPlayer.poster = item.poster;
    else videoPlayer.removeAttribute('poster');
    videoPlayer.src = item.url;
    videoDialog.showModal();
    videoPlayer.play().catch(() => {});
  }, {class: 'video-card-open', 'aria-label': '播放视频 ' + name});
  if (item.poster) {
    const cover = photo(item.poster, '');
    cover.className = 'video-card-media';
    cover.onerror = () => cover.replaceWith(videoFrame(item.url));
    open.append(cover);
  } else {
    open.append(videoFrame(item.url));
  }
  open.append(element('span', '播放视频', {class: 'video-card-play'}));
  card.append(open, element('span', name));
  const group = item.id.split('/').slice(1, -1).join(' / ');
  if (group) card.append(element('span', group));
  card.append(element('a', '下载视频', {href: item.url, download: item.name}));
  return card;
}

videoPlayer.onerror = () => { videoStatus.hidden = !videoDialog.open; };
videoDialog.onclose = () => {
  videoPlayer.pause();
  videoPlayer.removeAttribute('src');
  videoPlayer.load();
};

function refreshMaterial(id) {
  if (id.startsWith((materialFolder || '素材库') + '/')) {
    loadCatalog().then(() => {
      if (!nonLibraryViews.includes(view) || showsPoseWear()) renderCards();
      renderSlots();
    }).catch(() => announce('素材已更新，刷新页面可重新读取素材库。'));
  }
}

async function reviewMutation(control, action, item, done, error = announce) {
  control.disabled = true;
  try {
    await updatePhoto(action, {id: item.id});
    if (action === 'trash') clearPhotoPick(item.id);
    announce(action === 'restore' ? '已恢复到原位置' : '已移到待清理');
    const original = item.original || item.id;
    if (!original.startsWith(materialPath('素材库/待分类/'))) refreshMaterial(original);
    loadWorkflow();
    done();
  } catch (failure) {
    error(failure.message || '无法移动照片，请重试。');
  } finally {
    control.disabled = false;
  }
}

function clearPhotoPick(id) {
  if (selectedImages.has(id)) removeReference(id);
}

function confirmPhotoRemoval(id) {
  const name = id.split('/').at(-1);
  return confirm('将「' + name + '」移到待清理？可从待清理恢复。');
}

function deleteMaterialPhoto(scope, id) {
  if (!confirmPhotoRemoval(id)) return;
  const status = $(scope + '-delete-message');
  const dialog = $(scope === 'detail' ? 'detail' : 'posewear-detail');
  status.hidden = false;
  status.textContent = '正在移到待清理…';
  reviewMutation($(scope + '-delete'), 'trash', {id}, () => dialog.close(), (message) => {
    status.hidden = false;
    status.textContent = message;
  });
}

$('detail-delete').onclick = () => deleteMaterialPhoto('detail', active.images[angle].id);
$('posewear-delete').onclick = () => {
  const {row, angle} = posewearActive;
  deleteMaterialPhoto('posewear', row[8][angle][2]);
};

function openReview(item) {
  reviewingPhoto = item;
  $('review-original').href = item.url;
  showPhotoPreview($('photo-review-image'), item.url, item.thumb, item.id.split('/').at(-1));
  $('review-path').textContent = item.id;
  $('review-stars').value = item.record.stars || '0';
  $('review-mark').value = item.record.delete ? 'delete' : item.record.delete_review ? 'delete_review' : '';
  $('review-rename').value = item.record.rename || '';
  $('review-message').textContent = '';
  $('review-sources').replaceChildren();
  $('review-archive').hidden = !isDraftPhoto(item);
  $('review-archive').disabled = $('review-mark').value === 'delete';
  $('review-detail').showModal();
}

const reviewMaterialKinds = ['姿势', '服饰', '人脸', '氛围感'];

function quickReview(card, item, overall) {
  const controls = element('fieldset', '', {class: 'quick-review', 'aria-label': '快速审查'});
  const rating = element('div', '', {class: 'review-rating', role: 'group', 'aria-label': '评分'});
  const actions = element('div', '', {class: 'actions'});
  const status = element('span', '', {class: 'review-feedback', role: 'status'});
  const buttons = Array.from({length: 5}, (_, index) => {
    const stars = index + 1;
    return button('☆', () => save({stars: item.record.stars === stars ? 0 : stars}), {'aria-label': stars + ' 星'});
  });
  const recheck = button('待复核', () => save({delete: false, delete_review: !item.record.delete_review}));
  const remove = button('待删除', () => save({delete: true, delete_review: false}), {title: '立即移到待清理，可恢复'});
  const archive = button('通过并归档', async () => {
    if (approvalRunning) return announce('正在批量处理照片。');
    busy(true);
    try {
      await archiveWorkflowPhoto(archive, item, undefined, (message) => { status.textContent = message; }, null, true);
    } finally {
      busy(false);
    }
  }, {class: 'primary'});
  const rename = element('span', '', {class: 'review-feedback'});
  rating.append(...buttons);
  actions.append(remove);
  if (!overall) actions.append(recheck, archive);
  controls.append(rating, actions);
  if (!overall) controls.append(rename);
  const materialSummary = element('summary', '制作素材');
  const materialOptions = new Map();
  if (overall) {
    const materials = element('details');
    materials.append(materialSummary);
    for (const category of reviewMaterialKinds) {
      const row = element('div', '', {class: 'review-material-row', role: 'group', 'aria-label': category});
      const boxes = {};
      row.append(element('span', category));
      for (const [field, label] of [['material_queue', '选作素材'], ['material_done', '已生成']]) {
        const control = element('input', '', {type: 'checkbox'});
        control.onchange = () => save({material_kind: category, material_field: field, material_checked: control.checked});
        const option = element('label');
        option.append(control, label);
        row.append(option);
        boxes[field] = control;
      }
      materialOptions.set(category, boxes);
      materials.append(row);
    }
    controls.append(materials);
  }
  controls.append(status);
  sync();
  return controls;

  function sync() {
    const {stars, delete_review: flagged} = item.record;
    buttons.forEach((control, index) => {
      control.textContent = index < stars ? '★' : '☆';
      control.setAttribute('aria-pressed', String(stars === index + 1));
    });
    recheck.setAttribute('aria-pressed', String(!!flagged));
    archive.hidden = !archiveApproval(item);
    rename.hidden = !item.record.rename;
    rename.textContent = item.record.rename ? '建议改名为 ' + item.record.rename : '';
    if (overall) {
      const queued = item.record.material_queue || [];
      const generated = item.material_generated || [];
      const done = new Set([...(item.record.material_done || []), ...generated]);
      materialSummary.textContent = ['制作素材', queued.length ? '已选 ' + queued.join('、') : '',
        done.size ? '已生成 ' + [...done].join('、') : ''].filter(Boolean).join(' · ');
      for (const [category, boxes] of materialOptions) {
        boxes.material_queue.checked = queued.includes(category);
        boxes.material_done.checked = done.has(category);
        boxes.material_done.disabled = generated.includes(category);
        boxes.material_done.title = generated.includes(category) ? '工作台已有制作记录' : '';
      }
    }
  }

  function busy(enabled) {
    controls.disabled = enabled;
    if (!overall) card.querySelector('.card-open').disabled = enabled;
    if (enabled) card.dataset.saving = '1';
    else delete card.dataset.saving;
    card.dispatchEvent(new Event('reviewchange'));
  }

  async function save(fields) {
    if (approvalRunning) return announce('正在批量处理照片。');
    busy(true);
    status.textContent = fields.delete ? '正在移到待清理…' : '保存中…';
    try {
      const result = await updatePhoto('review', {id: item.id, ...fields});
      if (result.trashed) {
        finishReviewRemoval(item.id);
        return;
      }
      item.record = result.record;
      sync();
      status.textContent = '已保存';
      if (!fields.material_kind) refreshMaterial(item.id);
      if (overall && card.isConnected && ($('review-status').value !== '全部图片' || reviewMaterialSelection.size)) {
        loadReviewList('review', reviewPages.review);
      }
    } catch (error) {
      sync();
      status.textContent = error.message || '暂时无法保存审查。';
    } finally {
      busy(false);
    }
  }
}

function finishReviewRemoval(id) {
  clearPhotoPick(id);
  refreshMaterial(id);
  announce('已移到待清理');
  reloadAfterReviewRemoval();
}

function reloadAfterReviewRemoval() {
  const stage = workflowStage();
  loadWorkflow(stage);
  if (view === routes.review) loadReviewList('review', reviewPages.review);
  if (view === routes.trash) loadReviewList('trash', reviewPages.trash);
}

async function moveMarkedReviewPage(items) {
  if (approvalRunning || !confirm('将本页 ' + items.length + ' 张已标记待删除的照片移到待清理？照片可恢复。')) return;
  approvalRunning = true;
  const control = $('review-trash-page');
  control.disabled = true;
  const moved = [];
  const failures = [];
  try {
    for (const {id} of items) {
      try {
        await updatePhoto('trash', {id});
        moved.push(id);
        clearPhotoPick(id);
      } catch (error) {
        failures.push(error.message || '暂时无法移动照片');
      }
    }
  } finally {
    approvalRunning = false;
    control.disabled = false;
  }
  const material = moved.find((id) => id.startsWith((materialFolder || '素材库') + '/'));
  if (material) refreshMaterial(material);
  reloadAfterReviewRemoval();
  announce('已移到待清理 ' + moved.length + ' 张' + (failures.length ? '，失败 ' + failures.length + ' 张。' + failures[0] : ''));
}

function reviewListCard(kind, item) {
  const path = item.original || item.id;
  const name = item.name || path.split('/').at(-1);
  const card = element('article', '', {class: 'card archive-card'});
  const control = kind === 'draft'
    ? button('', () => openReview(item), {class: 'card-open', 'aria-label': '审查 ' + name})
    : photoPreviewLink(item.url, item.thumb, name);
  if (kind === 'draft') control.append(photo(item.thumb, ''));
  const caption = element('div', '', {title: path});
  caption.append(element('strong', name), element('span', path.split('/').slice(0, -1).join(' / '), {class: 'photo-directory'}));
  card.append(control, caption);
  if (kind !== 'trash') {
    card.append(quickReview(card, item, kind === 'review'));
  } else {
    if (item.retired) card.append(element('span', '已停用 · 待删除'));
    else {
      const restore = button('恢复到原位置', () => reviewMutation(restore, 'restore', item, () => loadReviewList('trash', reviewPages.trash)));
      card.append(restore);
    }
  }
  if (kind !== 'review') card.append(button('照片来历', () => showLineage(item.id)));
  return card;
}

async function loadReviewList(kind, page) {
  const token = ++reviewRequests[kind];
  const counter = $(kind + '-page');
  const cards = $(kind + '-cards');
  const moveMarked = $('review-trash-page');
  if (kind === 'review') moveMarked.hidden = true;
  cards.replaceChildren();
  counter.textContent = '读取中…';
  $(kind + '-prev').disabled = $(kind + '-next').disabled = true;
  const query = new URLSearchParams({page, sort: sortOrder(routes[kind])});
  if (kind === 'review') {
    query.set('overall', '1');
    query.set('q', $('review-search').value);
    query.set('status', $('review-status').value);
    for (const category of reviewMaterialSelection) query.append('material_kind', category);
  }
  for (const folder of kind === 'review' ? reviewFolders : trashFolders) query.append('folder', folder);
  try {
    const response = await fetch('/api/' + kind + '?' + query);
    if (!response.ok) throw new Error();
    const result = await response.json();
    if (token !== reviewRequests[kind] || view !== routes[kind]) return;
    reviewPages[kind] = result.page;
    $('count').textContent = result.total + ' 张';
    if (kind === 'review') visibleReviewFolders = result.items.map(({id}) => id.split('/').slice(0, -1).join('/'));
    cards.replaceChildren(...result.items.map((item) => reviewListCard(kind, item)));
    if (kind === 'review' && query.get('status') === '待删除' && result.items.length) {
      moveMarked.hidden = false;
      moveMarked.onclick = () => moveMarkedReviewPage(result.items);
    }
    const pageLabel = result.total ? '第 ' + result.page + ' / ' + result.pages + ' 页' : '';
    counter.textContent = result.items.length ? pageLabel
      : pageLabel ? pageLabel + ' · 本页没有可显示的照片' : '没有符合当前筛选的照片';
    $(kind + '-prev').disabled = result.page <= 1;
    $(kind + '-next').disabled = result.page >= result.pages;
  } catch {
    if (token === reviewRequests[kind]) counter.textContent = '暂时无法读取照片。';
  }
}

for (const kind of ['review', 'trash']) {
  $(kind + '-prev').onclick = () => loadReviewList(kind, reviewPages[kind] - 1);
  $(kind + '-next').onclick = () => loadReviewList(kind, reviewPages[kind] + 1);
}
$('review-filter').onsubmit = (event) => { event.preventDefault(); loadReviewList('review', 1); };
$('review-status').onchange = () => loadReviewList('review', 1);
const materialGroupNames = [routes.character, routes.posture];

const folderDialog = $('review-folder-dialog');
const folderSearch = $('review-folder-search');
const folderSort = $('review-folder-sort');
const folderTree = $('review-folder-tree');
const folderMessage = $('review-folder-message');
const folderSelected = $('review-folder-selected');
const folderChoice = new Set();
const folderExpanded = new Set();
let folderChildren = new Map();
let folderPicker;
let folderInfo = {};

function showFolderSelection(control, label, selection, names = {}) {
  const single = selection.size === 1 ? [...selection][0] : '';
  control.textContent = label + '：' + (single ? (names[single] || single.split('/').at(-1)) : selection.size ? '已选 ' + selection.size + ' 个' : '全部');
  control.title = [...selection].map((path) => names[path] || path).join('\n');
}

async function openFolderPicker(picker) {
  folderPicker = picker;
  const {name, selection, paths = [], endpoint, info = {}, category = false} = picker;
  folderInfo = info;
  folderChoice.clear();
  folderExpanded.clear();
  folderTree.replaceChildren();
  for (const folder of selection) folderChoice.add(folder);
  $('review-folder-title').textContent = '选择' + name;
  $('review-folder-hint').textContent = category ? '可同时勾选多个分类。' : '可多选。选中父文件夹时包含其所有子文件夹。';
  $('review-folder-items-title').textContent = category ? '分类' : '文件夹';
  $('review-folder-selected-title').textContent = category ? '已选分类' : '已选文件夹';
  for (const id of ['review-folder-sort-label', 'review-folder-sort', 'review-folder-date']) $(id).hidden = category;
  const searchLabel = category ? '搜索分类' : '搜索文件夹';
  folderSearch.setAttribute('aria-label', searchLabel);
  folderSearch.placeholder = category ? searchLabel : '搜索文件夹名或路径';
  folderSearch.value = '';
  folderMessage.textContent = endpoint ? '正在读取文件夹…' : '';
  setReviewFolderPaths([...paths, ...selection]);
  folderDialog.showModal();
  if (!endpoint) return;
  try {
    const response = await fetch(endpoint);
    if (!response.ok) throw new Error();
    const {folders, folderInfo: info = {}} = await response.json();
    if (!Array.isArray(folders)) throw new Error();
    if (folderPicker !== picker || !folderDialog.open) return;
    folderInfo = info;
    folderMessage.textContent = '';
    setReviewFolderPaths([...folders, ...folderChoice]);
  } catch {
    if (folderPicker === picker && folderDialog.open) folderMessage.textContent = '暂时无法读取完整目录。';
  }
}

$('review-folder-open').onclick = () => openFolderPicker({
  name: '审核文件夹', button: $('review-folder-open'), label: '文件夹', selection: reviewFolders,
  paths: [...Object.values(workflowViews), routes.archive, materialPath('素材库'), ...visibleReviewFolders],
  endpoint: '/api/review?folder_tree=1', apply: () => loadReviewList('review', 1),
});
$('workflow-folder-open').onclick = () => {
  const stage = workflowStage();
  openFolderPicker({
    name: workflowViews[stage] + '文件夹', button: $('workflow-folder-open'), label: '文件夹',
    selection: workflowFolders[stage], root: workflowViews[stage],
    endpoint: '/api/workflow?stage=' + stage + '&folder_tree=1', apply: () => loadWorkflow(stage, 1),
  });
};
$('archive-folder-open').onclick = () => openFolderPicker({
  name: '成图文件夹', button: $('archive-folder-open'), label: '文件夹', selection: archiveFolders,
  root: routes.archive, endpoint: '/api/final?folder_tree=1', apply: loadFinal,
});
$('trash-folder-open').onclick = () => openFolderPicker({
  name: '原文件夹', button: $('trash-folder-open'), label: '原文件夹', selection: trashFolders,
  endpoint: '/api/trash?folder_tree=1', apply: () => loadReviewList('trash', 1),
});
$('review-material-kind').onclick = () => openFolderPicker({
  name: '素材分类', button: $('review-material-kind'), label: '素材分类', selection: reviewMaterialSelection,
  paths: [...materialGroupNames, ...reviewMaterialKinds], category: true, apply: () => loadReviewList('review', 1),
});

function setReviewFolderPaths(paths) {
  folderChildren = new Map();
  for (const path of paths) {
    const parts = path.split('/');
    parts.forEach((_, index) => {
      const parent = parts.slice(0, index).join('/');
      if (!folderChildren.has(parent)) folderChildren.set(parent, new Set());
      folderChildren.get(parent).add(parts.slice(0, index + 1).join('/'));
    });
  }
  renderReviewFolders();
}

function renderReviewFolders() {
  for (const branch of folderTree.querySelectorAll('details')) {
    if (branch.open) folderExpanded.add(branch.dataset.path);
    else folderExpanded.delete(branch.dataset.path);
  }
  $('review-folder-date').textContent = folderSort.value.startsWith('created') ? '创建时间' : '修改时间';
  const term = folderSearch.value.trim().toLowerCase();
  const root = folderPicker.root || '';
  const category = folderPicker.category;
  if (term) {
    const matches = [...folderChildren.values()].flatMap((children) => [...children])
      .filter((path) => path !== root && (folderPicker.names?.[path] || path).toLowerCase().includes(term));
    folderTree.replaceChildren(...orderReviewFolders(matches, term).slice(0, 150).map((path) => reviewFolderOption(path, true)));
    if (!matches.length && !folderMessage.textContent) folderTree.append(element('p', category ? '没有匹配的分类。' : '没有匹配的文件夹。', {class: 'folder-empty'}));
    if (matches.length > 150) folderTree.append(element('p', '仅显示前 150 项，可输入更具体的路径。', {class: 'folder-empty'}));
  } else {
    folderTree.replaceChildren(...reviewFolderBranch(root));
    if (!folderTree.childElementCount && !folderMessage.textContent) {
      folderTree.append(element('p', category ? '暂无分类。' : '暂无子文件夹。', {class: 'folder-empty'}));
    }
  }
  countReviewFolders();
}

function orderReviewFolders(paths, exactPath = '') {
  if (folderPicker.category) return [...paths];
  const [field, direction] = folderSort.value.split('-');
  const sign = direction === 'desc' ? -1 : 1;
  return [...paths].sort((a, b) => {
    const exact = Number(b.toLowerCase() === exactPath) - Number(a.toLowerCase() === exactPath);
    if (exact) return exact;
    const names = nameCollator.compare(a.split('/').at(-1), b.split('/').at(-1)) || nameCollator.compare(a, b);
    if (field === 'name') return sign * names;
    const first = folderInfo[a]?.[field];
    const second = folderInfo[b]?.[field];
    if (first == null || second == null) return Number(first == null) - Number(second == null) || names;
    return sign * (first - second) || names;
  });
}

function reviewFolderBranch(parent) {
  return orderReviewFolders(folderChildren.get(parent) || []).map((path) => {
    const option = reviewFolderOption(path);
    if (!folderChildren.has(path)) return option;
    const branch = element('details', '', {'data-path': path});
    const summary = element('summary');
    summary.append(option);
    branch.append(summary);
    const loadChildren = () => {
      if (!branch.open || branch.childElementCount > 1) return;
      const children = element('div', '', {class: 'review-folder-children'});
      children.append(...reviewFolderBranch(path));
      branch.append(children);
    };
    branch.open = folderExpanded.has(path);
    loadChildren();
    branch.addEventListener('toggle', loadChildren);
    return branch;
  });
}

function folderLabel(path, showParent) {
  const parts = path.split('/');
  const name = folderPicker.names?.[path] || parts.at(-1);
  parts.pop();
  const label = element('span', '', {class: 'folder-label'});
  label.append(element('span', name));
  if (showParent && parts.length) label.append(element('small', parts.join(' / ')));
  return label;
}

const folderDateFormat = new Intl.DateTimeFormat('zh-CN', {year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', hour12: false});

function reviewFolderOption(path, fullPath = false) {
  const label = element('label', '', {class: 'review-folder-option', title: path});
  const check = element('input', '', {type: 'checkbox', 'aria-label': folderPicker.names?.[path] || path, value: path});
  check.checked = folderChoice.has(path);
  check.onchange = () => {
    if (check.checked) folderChoice.add(path);
    else folderChoice.delete(path);
    countReviewFolders();
  };
  const field = folderSort.value.startsWith('created') ? 'created' : 'modified';
  const timestamp = folderInfo[path]?.[field];
  label.append(check);
  if (!folderPicker.category) label.append(element('span', '', {class: 'folder-icon', 'aria-hidden': 'true'}));
  label.append(folderLabel(path, fullPath));
  if (!folderPicker.category) label.append(
    element('span', timestamp == null ? '—' : folderDateFormat.format(timestamp / 1000), {class: 'folder-date'}));
  return label;
}

function countReviewFolders() {
  $('review-folder-count').textContent = folderChoice.size + ' 个';
  $('review-folder-clear').disabled = !folderChoice.size;
  if (!folderChoice.size) {
    folderSelected.replaceChildren(element('p', folderPicker.category ? '当前范围为全部分类' : '当前范围为全部文件夹', {class: 'folder-empty'}));
    return;
  }
  folderSelected.replaceChildren(...[...folderChoice].map((path, index) => {
    const row = element('div', '', {class: 'folder-picked', title: path});
    const remove = element('button', '×', {type: 'button', 'aria-label': '移除 ' + (folderPicker.names?.[path] || path)});
    remove.onclick = () => {
      folderChoice.delete(path);
      for (const check of folderTree.querySelectorAll('input:checked')) {
        if (check.value === path) check.checked = false;
      }
      countReviewFolders();
      const buttons = folderSelected.querySelectorAll('button');
      (buttons[Math.min(index, buttons.length - 1)] || folderSearch).focus();
    };
    row.append(folderLabel(path, true), remove);
    return row;
  }));
}

folderSearch.oninput = renderReviewFolders;
folderSort.onchange = renderReviewFolders;
$('review-folder-clear').onclick = () => {
  folderChoice.clear();
  for (const check of folderTree.querySelectorAll('input:checked')) check.checked = false;
  countReviewFolders();
};
$('review-folder-apply').onclick = () => {
  const {button, label, selection, apply, names} = folderPicker;
  selection.clear();
  for (const folder of folderChoice) selection.add(folder);
  showFolderSelection(button, label, selection, names);
  folderDialog.close();
  apply();
};

const reviewFields = () => ({id: reviewingPhoto.id, stars: Number($('review-stars').value), rename: $('review-rename').value.trim(),
  delete: $('review-mark').value === 'delete', delete_review: $('review-mark').value === 'delete_review'});
$('review-mark').onchange = () => { $('review-archive').disabled = $('review-mark').value === 'delete'; };
$('review-form').onsubmit = async (event) => {
  event.preventDefault();
  const {id} = reviewingPhoto;
  const control = $('review-save');
  if (control.disabled) return;
  control.disabled = true;
  try {
    const result = await updatePhoto('review', reviewFields());
    $('review-detail').close();
    if (result.trashed) {
      finishReviewRemoval(id);
      return;
    }
    announce('审查已保存');
    refreshMaterial(id);
    if (workflowStage() === 'draft') loadWorkflow('draft');
    else loadReviewList('review', reviewPages.review);
  } catch (error) {
    $('review-message').textContent = error.message || '暂时无法保存审查。';
  } finally {
    control.disabled = false;
  }
};
$('review-delete').onclick = () => {
  const save = $('review-save');
  if (save.disabled) return;
  save.disabled = true;
  reviewMutation($('review-delete'), 'trash', reviewingPhoto, () => {
    $('review-detail').close();
    reloadAfterReviewRemoval();
  }, (message) => { $('review-message').textContent = message; }).finally(() => { save.disabled = false; });
};
$('review-archive').onclick = () => {
  const fields = reviewFields();
  const existing = reviewingPhoto.record;
  const changed = fields.stars !== (existing.stars || 0) || fields.delete !== !!existing.delete
    || fields.delete_review !== !!existing.delete_review || fields.rename !== (existing.rename || '');
  archiveWorkflowPhoto($('review-archive'), reviewingPhoto, () => {
    $('review-detail').close();
    if (view === routes.review) loadReviewList('review', reviewPages.review);
  }, (message) => { $('review-message').textContent = message; }, changed ? fields : null);
};
$('review-find-sources').onclick = async () => {
  const item = reviewingPhoto;
  const container = $('review-sources');
  container.textContent = '正在查找…';
  try {
    const response = await fetch('/api/review?' + new URLSearchParams({sources: item.id}));
    if (!response.ok) throw new Error();
    const {sources} = await response.json();
    if (item !== reviewingPhoto) return;
    container.replaceChildren(...sources.map((source) =>
      element('a', source.id, {href: source.url, target: '_blank', rel: 'noreferrer'})));
    if (!container.childElementCount) container.textContent = '未找到同一照片的库外原图。';
  } catch {
    if (item === reviewingPhoto) container.textContent = '暂时无法查找原图。';
  }
};

function archiveCard(url, label, showLineageButton = true) {
  const id = decodeURIComponent(url.slice('/image/'.length));
  const name = label || id.split('/').at(-1);
  const card = element('article', '', {class: 'card archive-card'});
  const link = photoPreviewLink(url, url.replace('/image/', '/thumb/'), name);
  card.append(link, element('span', name), element('a', '下载原图', {href: url, download: name}));
  if (showLineageButton) card.append(button('照片来历', () => showLineage(id)));
  return card;
}

function archivePage(items, order) {
  const groups = new Map();
  for (const url of items) {
    const parts = decodeURIComponent(url.slice('/image/'.length)).split('/');
    const category = order === 'default' ? (parts.length > 2 ? parts[1] : '其他') : '';
    if (!groups.has(category)) groups.set(category, element('div', '', {class: 'cards'}));
    groups.get(category).append(archiveCard(url));
  }
  return Array.from(groups, ([category, cards]) => {
    if (!category) return cards;
    const section = element('section', '');
    section.append(element('h3', category), cards);
    return section;
  });
}

function photoPager(kind, container, active, query, paint, empty) {
  const nav = $(kind + '-pagination');
  const previous = nav.querySelector('[data-prev]');
  const next = nav.querySelector('[data-next]');
  const indicator = nav.querySelector('span');
  let page = 1;
  let request = 0;
  async function load(target = 1, scroll = false) {
    if (!active()) return;
    const token = ++request;
    const params = query();
    params.set('page', target);
    previous.disabled = next.disabled = true;
    indicator.textContent = '读取中…';
    container.setAttribute('aria-busy', 'true');
    try {
      const response = await fetch('/api/' + kind + '?' + params);
      if (!response.ok) throw new Error();
      const result = await response.json();
      if (token !== request || !active()) return;
      page = result.page;
      container.replaceChildren(...paint(result, params));
      if (!result.total) container.textContent = empty();
      indicator.textContent = `第 ${page} / ${result.pages} 页`;
      nav.hidden = result.pages <= 1;
      previous.disabled = page <= 1;
      next.disabled = page >= result.pages;
      if (scroll) container.scrollIntoView({block: 'start'});
    } catch {
      if (token !== request || !active()) return;
      nav.hidden = true;
      container.replaceChildren(element('p', '暂时无法读取照片。'),
        button('重新加载', () => load(target, scroll)));
    } finally {
      if (token === request) container.removeAttribute('aria-busy');
    }
  }
  previous.onclick = () => load(page - 1, true);
  next.onclick = () => load(page + 1, true);
  return load;
}

const loadFinal = photoPager('final', $('final-cards'), () => view === routes.archive, () => {
  const params = new URLSearchParams({sort: sortOrder(routes.archive)});
  for (const folder of archiveFolders) params.append('folder', folder);
  return params;
}, (result, params) => {
  $('count').textContent = result.total + ' 张';
  return archivePage(result.items, params.get('sort'));
}, () => archiveFolders.size ? '所选文件夹暂无已归档成片。' : '暂无已归档成片。');

const loadHistory = photoPager('history', $('history'),
  () => view === routes.studio && document.querySelector('.studio-history').open,
  () => new URLSearchParams(),
  ({items}) => items.map((url) => photoPreviewLink(url, url.replace('/image/', '/thumb/'), decodeURIComponent(url.split('/').at(-1)))),
  () => '暂无成图');

document.querySelector('.studio-history').ontoggle = (event) => {
  if (event.target.open && view === routes.studio) loadHistory();
};

let galleryReturn;
function openStudio() {
  if (showsPoseWear() && !waitingFor) {
    galleryReturn = {
      hash: location.hash || '#posewear', category: $('posewear-category').value,
      query: $('posewear-query').value, page: posewearPage, top: window.scrollY,
      sections: [...posewearSections], series: [...posewearSeries],
      conditions: Object.fromEntries(Object.keys(photoFilters).map(id => [id, $(id).value])),
      conditionsOpen: $('photo-conditions').open,
      expanded: $('more-filters').getAttribute('aria-expanded'),
    };
  }
  waitingFor = null;
  if (location.hash === '#studio') selectView('试穿');
  else location.hash = 'studio';
}

$('resume-gallery').onclick = () => { location.hash = galleryReturn?.hash || '#posewear'; };

function encodeUpload(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve({upload: reader.result.split(',')[1]});
    reader.onerror = reject;
    reader.readAsDataURL(file);
  });
}

function requestReference(spec) {
  if (spec.file) return encodeUpload(spec.file);
  return {id: spec.id};
}

function validStudioSelection(mode, entries) {
  return entries.length && (mode !== 'tryon' || entries.some(([category]) => category === '服饰'))
    && (mode !== 'face' || entries.length === 2);
}

async function exportComposition() {
  if (exportingStudio) return;
  const mode = $('mode').value;
  const selected = studioEntries();
  const entries = zipEntries(selected);
  const textOnly = selected.filter((entry) => entry[0] !== '人脸' && entry[1].group && !entries.includes(entry));
  if (!entries.length || !validStudioSelection(mode, mode === 'tryon' ? [...entries, ...textOnly] : entries)) {
    announce(mode === 'face' ? '只换脸的 ZIP 需要勾选底图和人脸。'
      : mode === 'tryon' ? '只换服饰的 ZIP 需要服饰图片或服饰库提示词。' : '请勾选要随 ZIP 导出的参考图。');
    return;
  }
  const size = $('size').value;
  exportingStudio = true;
  syncZipButton();
  try {
    const images = await Promise.all(withPersonViews(entries).map(async ([role, spec]) => ({
      role: mode !== 'compose' && role === '氛围感' ? '整图参考' : role,
      category: spec.group?.subcategory || role,
      name: spec.group?.name || spec.name, angle: referenceAngle(spec),
      ...(isPose(spec) ? {include_original: zipPoseOriginals.has(spec.id)} : {}),
      ...await requestReference(spec),
    })));
    const response = await fetch('/api/composition', {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({mode, size, images}),
    });
    if (!response.ok) throw new Error((await response.json()).error);
    const url = URL.createObjectURL(await response.blob());
    const link = element('a', '', {href: url, download: `生图组合-${mode}-${size}-${new Date().toISOString().replace(/[:.]/g, '-')}.zip`});
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
    announce('已导出生图组合 ZIP');
  } catch (error) {
    announce(error.message || '暂时无法导出组合。');
  } finally {
    exportingStudio = false;
    syncZipButton();
  }
}

$('export-studio').onclick = exportComposition;
$('export-mobile').onclick = async () => {
  const picked = compositionEntries();
  if (!picked.length) {
    announce('请先选择要同步到手机的素材。');
    return;
  }
  const control = $('export-mobile');
  control.disabled = true;
  try {
    const unique = new Map(withPersonViews(picked).map((entry) => [entry[1].id || entry[1].file, entry]));
    const images = [...unique.values()].map(([role, spec]) => ({
      id: spec.id, role, category: spec.group?.subcategory || role,
      name: spec.group?.name || spec.name, angle: referenceAngle(spec),
      zh: materialText(spec, 'zh'), en: materialText(spec, 'en'),
      ...(role === '人脸' && spec.group?.id ? {person_group: spec.group.id} : {}),
      group_id: references.get(spec.id)?.group.id || spec.group?.id,
      cover: spec.cover === true || spec.group?.images?.[0]?.id === spec.id,
      include_original: isPose(spec) && zipPoseOriginals.has(spec.id),
    }));
    const response = await fetch('/api/mobile-library', {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({images}),
    });
    if (!response.ok) throw new Error((await response.json()).error);
    const url = URL.createObjectURL(await response.blob());
    element('a', '', {href: url, download: `mobile-materials-${new Date().toISOString().slice(0, 10)}.zip`}).click();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
    announce('已导出手机素材包');
  } catch (error) {
    announce(error.message || '暂时无法导出手机素材包。');
  } finally {
    control.disabled = false;
  }
};

async function generate() {
  const key = $('key').value.trim();
  const mode = $('mode').value;
  const selected = studioEntries();
  if (!validStudioSelection(mode, selected)) {
    $('status').textContent = '请选好所需参考图。只换脸需要人脸和整图，只换服饰需要服饰。';
    return;
  }
  if (selected.length > 3) {
    $('status').textContent = '网页生成最多使用三张参考图。请减少参考图，或导出 ZIP 交给 Codex。';
    return;
  }
  if (!key) {
    $('status').textContent = '请输入 OpenAI API Key。';
    $('key').focus();
    return;
  }
  $('generate').disabled = true;
  $('status').textContent = '正在生成，完成后会保存到工作台成图…';
  const prompt = compositionPrompt(selected);
  const size = $('size').value;
  $('key').value = '';
  try {
    const images = await Promise.all(selected.map(async ([role, spec]) => ({
      ...await requestReference(spec), role, category: spec.group?.subcategory || role, name: spec.group?.name || spec.name,
    })));
    const name = selected.filter(([role, spec]) => role !== '人脸' && spec.group)
      .map(([, spec]) => spec.group.name).join('·').slice(0, 120);
    const response = await fetch('/api/generate', {method: 'POST', headers: {'Content-Type': 'application/json', Authorization: `Bearer ${key}`}, body: JSON.stringify({images, prompt, size, mode, name})});
    const result = await response.json();
    if (!response.ok) {
      $('status').textContent = result.error;
      return;
    }
    const download = element('a', '下载成图', {href: result.image, download: ''});
    const original = selected[0][1];
    const comparison = element('div', '', {class: 'comparison'});
    const source = original.file ? URL.createObjectURL(original.file) : original.url;
    if (original.file) comparison.dataset.objectUrl = source;
    if ($('result').firstElementChild?.dataset.objectUrl) URL.revokeObjectURL($('result').firstElementChild.dataset.objectUrl);
    comparison.append(photo(source, '参考原图'), photo(result.image, '生成结果'));
    $('result').replaceChildren(comparison, download);
    $('result').hidden = false;
    $('status').textContent = '生成完成，已保存到工作台成图。';
    loadHistory();
    loadWorkflow();
  } catch {
    $('status').textContent = '请求中断，请检查本机工作台和网络。';
  } finally {
    $('generate').disabled = false;
  }
}

function route() {
  showDirectory(false);
  let target;
  try { target = decodeURIComponent(location.hash.slice(1)); } catch { return; }
  if (!target || target === 'all' || target === routes.all) target = 'posewear';
  if (view === routes.studio && !waitingFor && galleryReturn?.hash === (location.hash || '#posewear')) {
    const saved = galleryReturn;
    const galleryView = ['favorites', 'recent'].includes(target) ? routes[target] : upstreamView;
    $('posewear-category').value = saved.category;
    $('posewear-category').hidden = galleryView === upstreamView;
    $('posewear-query').value = saved.query;
    posewearPage = saved.page;
    for (const [selection, previous] of [[posewearSections, saved.sections], [posewearSeries, saved.series]]) {
      selection.clear();
      for (const value of previous) selection.add(value);
    }
    $('more-filters').setAttribute('aria-expanded', saved.expanded);
    for (const [id, value] of Object.entries(saved.conditions)) $(id).value = value;
    $('photo-conditions').open = saved.conditionsOpen;
    selectView(galleryView, false);
    syncPhotoConditions();
    window.scrollTo(0, saved.top);
    return;
  }
  window.scrollTo(0, 0);
  const legacyMood = ['texture', 'light', 'location', 'composition', 'expression', 'base', '质感', '光影', '光影与质感', '场景', '构图', '表情', '底图', '氛围感'];
  if (legacyMood.includes(target.replace(/^posewear\//, ''))) target = 'posewear/mood';
  if (target === '待分类') target = 'pending';
  if (['anime', 'posewear/anime', '动画服装'].includes(target)) target = 'posewear/costume';
  if (['ready', '待审查成图', '待审核成图'].includes(target)) target = 'draft';
  if (['depth', 'posewear/depth', '深度姿势', 'posewear/pose'].includes(target)) target = 'posewear/posture';
  if (target === 'posewear/portrait') target = 'posewear/character';
  if (target === '成图归档') target = 'archive';
  if (target === 'scene' || target === '整图参考') target = 'posewear/posture';
  if (Object.hasOwn(assetTabs, target)) target = `posewear/${target}`;
  if (target === 'posewear' || target.startsWith('posewear/')) {
    $('posewear-category').value = target.split('/')[1] || '';
    if ($('posewear-category').selectedIndex === -1) $('posewear-category').value = '';
    $('posewear-category').hidden = true;
    $('posewear-query').value = '';
    posewearPage = 0;
    selectView(upstreamView);
    return;
  }
  if (Object.hasOwn(routes, target)) target = routes[target];
  if (nonLibraryViews.includes(target)) waitingFor = null;
  if (['收藏', '最近浏览'].includes(target)) {
    $('posewear-category').value = '';
    $('posewear-category').hidden = false;
    $('posewear-query').value = '';
    posewearPage = 0;
  }
  if (views.includes(target)) selectView(target);
  else if (target.startsWith('ref=')) {
    const reference = references.get(materialPath(target.slice(4)));
    if (reference) openDetail(reference.group, reference.image);
    else ensureCatalog();
  }
}

let pendingPage = 1;
let pendingRequest = 0;
let reviewing;
let importMode;
let reviewImageReady = false;
let importBusy = false;

const importName = (item) => (item.name || '').replace(/\.[^.]+$/, '');
const importSource = (item) => /^https?:\/\//i.test(item.source || '') ? item.source : '';

function pendingApproval(item) {
  const category = libraryCategory(item.category);
  if (libraryViews.includes(category)) {
    return {id: item.id, confirmed: true, name: importName(item), category,
      source: importSource(item), zh: item.zh || '', en: item.en || ''};
  }
}

async function loadPending(page = pendingPage) {
  const request = ++pendingRequest;
  $('pending-approval').hidden = true;
  $('cards').replaceChildren();
  $('empty').hidden = true;
  $('count').textContent = '';
  $('pending-page').textContent = '读取中…';
  $('pending-prev').disabled = $('pending-next').disabled = true;
  try {
    const params = new URLSearchParams({page, sort: sortOrder(routes.pending)});
    for (const category of pendingCategories) params.append('category', category);
    for (const folder of pendingFolders) params.append('folder', folder);
    const response = await fetch(`/api/pending?${params}`);
    if (!response.ok) throw new Error();
    const {items, total, page: current, size} = await response.json();
    if (view !== routes.pending || request !== pendingRequest) return;
    pendingPage = current;
    const pages = Math.ceil(total / size);
    $('count').textContent = `${total} 张`;
    $('pending-prev').disabled = current <= 1;
    $('pending-next').disabled = current >= pages;
    $('pending-page').textContent = total ? `第 ${current} / ${pages} 页`
      : pendingCategories.size || pendingFolders.size ? '没有符合筛选的待入库素材' : '待分类为空';
    renderApproval('pending', 'approve', $('cards'), items, (item) => {
      const card = element('article', '', {class: 'card'});
      const open = button('', () => openImport('approve', item), {class: 'card-open', 'aria-label': `审查${item.name}`});
      const info = element('span', '', {class: 'card-info'});
      const detail = item.character_view ? `人物资产 / ${item.character_view}${item.inferred ? ' / 推演待确认' : ' / 提供的原图'}`
        : item.category ? `建议分类 ${libraryCategory(item.category)}` : '选择分类';
      info.append(element('strong', importName(item)), element('span', detail));
      open.append(photo(item.thumb, ''), info);
      card.append(open);
      return card;
    }, pendingApproval, loadPending);
  } catch {
    if (view === routes.pending && request === pendingRequest) $('pending-page').textContent = '无法读取待分类，请刷新重试。';
  }
}

$('pending-prev').onclick = () => loadPending(pendingPage - 1);
$('pending-next').onclick = () => loadPending(pendingPage + 1);
$('pending-folder-open').onclick = () => openFolderPicker({
  name: '待入库文件夹', button: $('pending-folder-open'), label: '文件夹', selection: pendingFolders,
  root: materialPath('素材库/待分类'), endpoint: '/api/pending?folder_tree=1', apply: () => loadPending(1),
});
$('pending-category').onclick = () => openFolderPicker({
  name: '待入库建议分类', button: $('pending-category'), label: '建议分类', selection: pendingCategories,
  paths: [...materialGroupNames, ...Array.from($('import-category').options).slice(1).map((option) => option.value), 'uncategorized'],
  names: {uncategorized: '未指定分类'}, category: true, apply: () => loadPending(1),
});

function syncImport() {
  const raw = importMode === 'raw';
  $('original-asset-field').hidden = !raw;
  $('import-category-field').hidden = $('import-metadata').hidden = raw;
  $('import-category').required = $('import-name').required = !raw;
  const character = !raw && $('import-category').value === '人脸' &&
    (importMode === 'derive' || !!reviewing?.character_view);
  $('character-import').hidden = !character;
  $('character-name').required = character && !!$('character-view').value;
  $('character-view').required = character && !!$('character-name').value.trim();
  for (const id of ['character-view', 'character-name', 'character-inferred']) $(id).disabled = importMode === 'approve';
  $('import-file').required = raw;
  $('import-file-field').hidden = importMode === 'approve';
  $('import-file-label').textContent = raw ? '原图' : '替换为已处理图片（可选）';
  $('import-source-label').textContent = raw ? '来源（链接或备注，可选）' : '来源网址（可选）';
  $('import-lineage').hidden = raw;
  $('import-delete').hidden = importMode !== 'approve';
  $('import-delete').disabled = importBusy;
  $('import-save').disabled = importBusy || (!raw && (!reviewImageReady || !libraryViews.includes($('import-category').value)));
  $('import-save').textContent = raw ? '保存到待审查原图' : importMode === 'derive' ? '送入素材待入库' : '确认入库';
}

function openImport(mode, item) {
  if (importBusy) return;
  $('import-form').reset();
  importMode = mode;
  reviewing = item;
  reviewImageReady = false;
  $('import-title').textContent = {raw: '保存原图', derive: '制作素材', approve: '确认素材入库'}[mode];
  $('import-preview').hidden = !item;
  $('import-status').textContent = '';
  const preview = $('review-image');
  preview.onload = preview.onerror = null;
  preview.removeAttribute('src');
  if (item) {
    $('import-category').value = libraryCategory(item.category || '');
    $('import-name').value = importName(item);
    $('character-view').value = item.character_view || '';
    $('character-name').value = item.character || '';
    $('character-inferred').checked = !!item.inferred;
    for (const field of ['zh', 'en']) $('import-' + field).value = item[field] || '';
    $('import-source').value = importSource(item);
    preview.alt = item.name;
    preview.onload = () => { reviewImageReady = true; syncImport(); };
    preview.onerror = () => { $('import-status').textContent = '原图无法读取。'; };
    preview.src = item.url;
  }
  syncImport();
  $('import-dialog').showModal();
}

$('import-open').onclick = () => openImport('raw');
$('import-lineage').onclick = () => showLineage(reviewing.id);
$('import-category').onchange = syncImport;
$('character-view').onchange = $('character-name').oninput = syncImport;
$('import-delete').onclick = async () => {
  if (importMode !== 'approve' || importBusy || !confirmPhotoRemoval(reviewing.id)) return;
  importBusy = true;
  syncImport();
  const status = $('import-status');
  status.textContent = '正在移到待清理…';
  await reviewMutation($('import-delete'), 'trash', reviewing, () => {
    $('import-dialog').close();
    if (view === routes.pending) loadPending();
  }, (message) => { status.textContent = message; });
  importBusy = false;
  syncImport();
};
$('import-form').onsubmit = async (event) => {
  event.preventDefault();
  if (importBusy) return;
  const mode = importMode;
  const item = reviewing;
  const file = $('import-file').files[0];
  if (mode === 'raw' && !file) return;
  if (mode !== 'raw' && (!reviewImageReady || !libraryViews.includes($('import-category').value))) return;
  if (file && file.size > 20 * 1024 * 1024) {
    $('import-status').textContent = '请选择 20 MB 以内的图片。';
    return;
  }
  importBusy = true;
  syncImport();
  $('import-status').textContent = '正在保存…';
  try {
    const source = $('import-source').value;
    if (mode === 'raw') {
      await updatePhoto('import', {filename: file.name, source, asset_group: $('original-asset-group').value, ...await encodeUpload(file)});
    } else {
      const payload = Object.fromEntries(['name', 'zh', 'en'].map((key) => [key, $('import-' + key).value]));
      await updatePhoto(mode === 'derive' ? 'material' : 'approve', {
        ...payload, category: $('import-category').value, source, id: item.id,
        ...(mode === 'derive' && $('import-category').value === '人脸' ? {
          character: $('character-name').value.trim(), character_view: $('character-view').value,
          inferred: $('character-inferred').checked,
        } : {}),
        ...(mode === 'derive' && file ? await encodeUpload(file) : {}),
        confirmed: mode === 'approve',
      });
    }
    $('import-dialog').close();
    announce({raw: '原图已保存', derive: '候选已保存，可在素材待入库确认', approve: '素材已确认入库'}[mode]);
    if (mode === 'approve') {
      loadPending();
      refreshMaterial(item.id);
      loadWorkflow();
    } else {
      const next = mode === 'raw' ? '#original' : '#pending';
      if (location.hash === next) route();
      else location.hash = next;
      loadWorkflow();
    }
  } catch (error) {
    $('import-status').textContent = error.message || '暂时无法保存图片。';
  } finally {
    importBusy = false;
    syncImport();
  }
};

$('navigation').addEventListener('click', (event) => {
  const target = event.target.dataset.view;
  if (target) {
    waitingFor = null;
    const destination = event.target.dataset.remote ? `posewear/${event.target.dataset.remote}` : Object.keys(routes).find((key) => routes[key] === target);
    if (location.hash === `#${destination}`) route();
    else location.hash = destination;
  }
});
$('query').oninput = renderCards;
$('local-category').onchange = () => { location.hash = $('local-category').value; };
$('result-sort').onchange = () => {
  viewSorts.set(view, $('result-sort').value);
  const stage = workflowStage();
  if (stage) loadWorkflow(stage, 1);
  else if (view === routes.review || view === routes.trash) loadReviewList(view === routes.review ? 'review' : 'trash', 1);
  else if (view === routes.pending) loadPending(1);
  else if (view === routes.archive) loadFinal();
  else {
    posewearPage = 0;
    renderCards();
  }
};
$('facet').onchange = renderCards;
for (const [id, options] of Object.entries(photoFilters)) {
  const control = $(id);
  control.append(...Object.keys(options).map((label) => element('option', label, {value: label})));
  control.onchange = () => {
    posewearPage = 0;
    syncPhotoConditions();
    renderCards();
  };
}
$('clear-conditions').onclick = () => {
  posewearPage = 0;
  resetPhotoConditions();
  renderCards();
};
$('random').onclick = () => {
  const entry = displayed[Math.floor(Math.random() * displayed.length)];
  if (entry) openDetail(entry.group, entry.image);
};
$('theme').onclick = () => {
  theme = theme === 'dark' ? 'light' : 'dark';
  save('theme', theme);
  setTheme();
};
$('prev').onclick = () => turn(-1);
$('next').onclick = () => turn(1);
$('detail-language').onchange = showDetailPrompt;
$('copy-detail').onclick = () => copy($('detail-prompt').textContent);
$('detail-lineage').onclick = () => showLineage(active.images[angle].id);
$('copy-link').onclick = () => copy(`${location.origin}/#ref=${encodeURIComponent(active.images[angle].id)}`);
$('detail-favorite').onclick = () => {
  favorite(active);
  renderCards();
};
$('pick').onclick = () => {
  const image = active.images[angle];
  setPick(active.category, {...image, group: active});
  announce(`${active.category}已加入组合`);
  if (waitingFor) {
    $('detail').close();
    openStudio();
  } else $('pick').textContent = '已在组合中';
};
$('studio-open').onclick = openStudio;
$('studio-language').onchange = $('studio-real-camera').onchange = () => buildPrompt();
$('size').onchange = () => buildPrompt();
$('notes').oninput = $('studio-mood').oninput = () => buildPrompt();
$('mode').onchange = renderSlots;
$('copy-combined').onclick = () => copy($('combined').value);
$('clear-combined').onclick = () => {
  tray.clear();
  save('posewearTray', []);
  for (const spec of picks.values()) if (spec.file) URL.revokeObjectURL(spec.thumb);
  picks.clear();
  $('notes').value = $('studio-mood').value = '';
  $('studio-real-camera').checked = false;
  selectionOrder.clear();
  zipPoseOriginals.clear();
  zipExcluded.clear();
  renderSlots();
};
$('generate').onclick = generate;
document.querySelectorAll('[data-close]').forEach((control) => { control.onclick = () => control.closest('dialog').close(); });
document.addEventListener('keydown', (event) => {
  if (event.ctrlKey || event.metaKey || event.altKey || event.target.matches('input, textarea, select')) return;
  if ($('posewear-detail').open) {
    if (['ArrowLeft', 'ArrowRight'].includes(event.key)) {
      event.preventDefault();
      movePoseWear(event.key === 'ArrowRight' ? 1 : -1);
    } else if (['ArrowUp', 'ArrowDown'].includes(event.key)) {
      event.preventDefault();
      const total = posewearActive.row[8].length;
      posewearActive.angle = (posewearActive.angle + (event.key === 'ArrowDown' ? 1 : -1) + total) % total;
      showPoseWearImage();
    } else if (event.key.toLowerCase() === 'f') $('star-posewear').click();
    else if (event.key.toLowerCase() === 'a') $('tray-posewear').click();
    else if (event.key.toLowerCase() === 'c') $('copy-posewear').click();
  } else if ($('detail').open && ['ArrowLeft', 'ArrowRight'].includes(event.key)) {
    event.preventDefault();
    turn(event.key === 'ArrowRight' ? 1 : -1);
  } else if (!document.querySelector('dialog[open]') && event.key === '/' && view !== '试穿' && (showsPoseWear() || !$('filters').hidden)) {
    event.preventDefault();
    $(showsPoseWear() ? 'posewear-query' : 'query').focus();
  }
});
window.addEventListener('hashchange', route);
let catalogVersion = 0;
async function loadCatalog() {
  const version = ++catalogVersion;
  const response = await fetch('/api/library');
  if (!response.ok) throw new Error();
  const {groups, posewear, folder, sections = {}, sectionInfo = {}} = await response.json();
  if (version !== catalogVersion) return;
  librarySections = sections;
  librarySectionInfo = sectionInfo;
  if (folder !== materialFolder) {
    materialFolder = folder;
    const saved = [...favorites].map(materialPath);
    favorites.clear();
    for (const id of saved) favorites.add(id);
    recent = recent.map(materialPath);
  }
  const previousIds = new Map(groups.flatMap((group) => (group.previousIds || []).map((id) => [id, group.id])));
  if ([...favorites].some((id) => previousIds.has(id))) {
    const updated = [...favorites].map((id) => previousIds.get(id) || id);
    favorites.clear();
    for (const id of updated) favorites.add(id);
    save('favorites', [...favorites]);
  }
  if (recent.some((id) => previousIds.has(id))) {
    recent = [...new Set(recent.map((id) => previousIds.get(id) || id))];
    save('recent', recent);
  }
  posewearIndex = posewear;
  indexedPoseWear = new Map(Object.entries(posewear).flatMap(([type, rows]) => rows.map((row) => [posewearKey(type, row), [type, row]])));
  catalog = groups;
  albums.clear();
  references.clear();
  for (const group of groups) {
    albums.set(group.id, group);
    for (const image of group.images) {
      // Older four-view folders can carry the view only in the filename.
      if (group.category === '人脸' && !image.character_view) {
        const file = image.id.split('/').at(-1);
        const namedView = /^(?:[1-4][-_. ]+)?(正脸|正面整体|侧面整体|背面整体)(?=[-.]|$)/.exec(file);
        if (namedView) image.character_view = namedView[1];
      }
      references.set(image.id, {group, image});
      if (image.previousId) references.set(image.previousId, {group, image});
      for (const id of image.previousIds || []) references.set(id, {group, image});
      if (image.legacyPoseId) references.set(image.legacyPoseId, {group, image});
    }
  }
}

let catalogRequest;
function ensureCatalog() {
  if (catalogRequest) return;
  catalogRequest = loadCatalog().then(() => {
    if (!nonLibraryViews.includes(view) || showsPoseWear()) renderCards();
    renderSlots();
    if (location.hash.startsWith('#ref=')) route();
  }).catch(() => {
    catalogRequest = undefined;
    if (!nonLibraryViews.includes(view) || showsPoseWear()) {
      $('empty').hidden = false;
      $('empty').textContent = '无法读取参考库，请检查本机工作台和索引文件。';
    }
  });
}

setTheme();
renderSlots();
route();
if (!workflowStage()) loadWorkflow();
