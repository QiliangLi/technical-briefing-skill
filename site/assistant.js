const scenes = [
  {
    label: '讨论中推荐', title: '聊到一个问题，\n找回一篇旧文。',
    summary: '照常讨论就好。往期日报里有能帮上忙的资料时，助手会在原话题下补充一两条。',
    speaker: '阿林', question: '把不常用的 KV 缓存放到 SSD，有人测过首个词元的延迟吗？',
    reply: '可以参考 uGDS 的原型测试。LMCache 命中时，首个词元的等待时间缩短了 62.7%。不过，没命中的请求能快多少，还得另测。',
    source: 'uGDS · 从 SSD 直达显存', date: '2026-10-27', item: 'ada8f3547af65d6b8dfc29be',
  },
  {
    label: '新一期提醒', title: '上次的讨论，\n今天有了下文。',
    summary: '新日报发布后，助手会对照群里最近的讨论，挑出至多三条相关内容。没有合适的就不发。',
    speaker: '前一天 · 阿林', question: 'Agent 在等工具返回时，能不能提前把缓存读出来？',
    reply: '今天日报里的 TripleKV 试过这个办法。它预测工具耗时，提前把缓存读到主存。单卡测试中，关键路径上需要读 SSD 的请求占比降到了 10% 以下。',
    source: 'TripleKV · 利用工具等待时间预取', date: '2026-12-09', item: '92726bcf94b204d14f5079f7',
  },
  {
    label: '验证想法', title: '一个新想法，\n先看看谁试过。',
    summary: '把想法说出来。助手会对照已有方案和研究证据，指出哪些结果可以参考，还有哪些问题要验证。',
    speaker: '阿林', question: '我想只把最可能复用的缓存写进 SSD，减少写入。这个思路靠谱吗？',
    reply: 'Gandalf 也做了选择性写入。测试里写入量少了，但缓存未命中的比例更高。建议同时测写入量和未命中率，看看能否接受这个代价。',
    source: 'Gandalf · 选择性写入的代价', date: '2026-12-07', item: 'a19115a544668580ed9d86e5',
  },
  {
    label: '直接提问', title: '记不清哪一期？\n直接问它。',
    summary: '在群里 @ 日报助手，或者私聊它。说出你记得的几个线索，就能从已发布的资料中查找出处。',
    speaker: '阿林', question: '@日报助手 之前有篇用无损压缩扩大 KV 缓存、还不用改推理引擎的文章，叫什么？',
    reply: '你找的可能是 12 月 7 日的 LoomKV。测试里，BF16 缓存压缩后只占原来空间的 71%。如果容量本来就够，吞吐收益就不明显了。',
    source: 'LoomKV · 无损压缩 KV 缓存', date: '2026-12-07', item: '83703bb1f59acef12df03df7',
  },
];

const select = selector => document.querySelector(selector);
const chapters = [...document.querySelectorAll('.chapters button')];
const reduced = matchMedia('(prefers-reduced-motion: reduce)');
const duration = 60;
const interval = duration / scenes.length;
const timeline = select('#timeline');
const toggle = select('#toggle');
let active = -1;
let time = 0;
let startTime = 0;
let running = false;
let frame;
let effects = [];

function showScene(index, animate) {
  active = index;
  const scene = scenes[index];
  chapters.forEach((button, n) => button.setAttribute('aria-pressed', n === index));
  for (const [id, value] of Object.entries({
    mode: scene.label, headline: scene.title, summary: scene.summary,
    speaker: scene.speaker, question: scene.question, reply: scene.reply,
  })) {
    select('#' + id).textContent = value;
  }
  select('#source span').textContent = scene.date.slice(5).replace('-', '/') + '　' + scene.source;
  select('#source').href = 'https://qiliangli.github.io/technical-briefing-skill/archive/issues/'
    + scene.date + '/email.html#item-' + scene.item;
  effects.forEach(effect => effect.cancel());
  effects = [];
  if (animate && !reduced.matches) {
    for (const [selector, delay] of [['.narrative', 0], ['.ask', 550], ['.answer', 3650]]) {
      const effect = select(selector).animate(
        [{ opacity: 0, transform: 'translateY(14px)' }, { opacity: 1, transform: 'none' }],
        { duration: 500, easing: 'ease-out', fill: 'backwards', delay }
      );
      effect.pause();
      effects.push(effect);
    }
  }
}

function seek(seconds, animate = false) {
  time = Math.max(0, Math.min(duration, seconds));
  const index = Math.min(scenes.length - 1, Math.floor(time / interval));
  if (index !== active || !animate) showScene(index, animate);
  for (const effect of effects) effect.currentTime = (time - interval * index) * 1000;
  select('#source').inert = effects.length > 0 && time - interval * index < 3.65;
  timeline.value = time;
  select('#clock').textContent = time === duration ? '01:00' : '00:' + String(Math.floor(time)).padStart(2, '0');
}

function tick(now) {
  seek((now - startTime) / 1000, true);
  if (time >= duration) pause();
  else frame = requestAnimationFrame(tick);
}

function pause() {
  running = false;
  cancelAnimationFrame(frame);
  toggle.setAttribute('aria-label', time === duration ? '重播' : '播放');
  select('#toggle use').setAttribute('href', '#play');
}

function play() {
  if (running) pause();
  if (time === duration) time = 0;
  if (time % interval === 0) active = -1;
  running = true;
  startTime = performance.now() - time * 1000;
  toggle.setAttribute('aria-label', '暂停');
  select('#toggle use').setAttribute('href', '#pause');
  frame = requestAnimationFrame(tick);
}

function jump(index) {
  seek(((index + scenes.length) % scenes.length) * interval);
  pause();
}

select('#watch').onclick = () => {
  select('#demo').scrollIntoView({ block: 'start' });
  toggle.focus({ preventScroll: true });
  time = 0;
  play();
};
toggle.onclick = () => running ? pause() : play();
select('#prev').onclick = () => jump(active - 1);
select('#next').onclick = () => jump(active + 1);
chapters.forEach((button, index) => button.onclick = () => jump(index));
timeline.oninput = () => { seek(Number(timeline.value)); pause(); };
document.addEventListener('visibilitychange', () => { if (document.hidden) pause(); });
select('#source').addEventListener('click', pause);
seek(0);

for (const button of document.querySelectorAll('.questions button')) {
  const question = button.querySelector('span');
  button.setAttribute('aria-label', '复制问题 ' + question.textContent);
  button.onclick = async () => {
    try {
      await navigator.clipboard.writeText(question.textContent);
      select('#feedback').textContent = '已复制。在飞书群里 @ 日报助手后粘贴即可。';
    } catch {
      const range = document.createRange();
      range.selectNodeContents(question);
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      select('#feedback').textContent = '问题已选中，请手动复制。';
    }
  };
}
