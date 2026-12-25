import type { SettingsTabId } from './tabs';

export interface SettingsSearchItem {
  anchorId: string;
  tab: SettingsTabId;
  tabLabel: string;
  title: string;
  desc: string;
  keywords: string;
}

export const SETTINGS_SEARCH_INDEX: SettingsSearchItem[] = [
  // ── 常规 · 通用 ──
  {
    anchorId: 'general-import',
    tab: 'general',
    tabLabel: '通用',
    title: '导入媒体策略',
    desc: '保留在原位、拷贝到资源库或每次导入时询问',
    keywords: 'import media copy library mode 导入 媒体 拷贝 原位 资源库',
  },
  {
    anchorId: 'general-quit',
    tab: 'general',
    tabLabel: '通用',
    title: '退出清理行为',
    desc: '关闭窗口或退出应用时自动清理片段字幕与视频代理',
    keywords: 'quit exit cleanup proxy segment 退出 关闭 清理 代理 缓存',
  },
  {
    anchorId: 'general-chapter',
    tab: 'general',
    tabLabel: '通用',
    title: '章节命名与标签颜色',
    desc: '章节默认名称模板与色板预设标签管理',
    keywords: 'chapter naming label color 章节 命名 颜色 标签',
  },
  {
    anchorId: 'general-review',
    tab: 'general',
    tabLabel: '通用',
    title: '核对台交互偏好',
    desc: '跳转定位偏移、自动回放、快捷键与选中跟随行为',
    keywords: 'review interaction seek jump playback 核对台 交互 跳转 回放',
  },

  // ── 常规 · 外观 ──
  {
    anchorId: 'appearance-theme',
    tab: 'appearance',
    tabLabel: '外观',
    title: '外观模式（日间 / 夜间）',
    desc: '跟随系统外观或强制使用浅色 / 深色工作室主题',
    keywords: 'theme dark light system appearance 主题 深色 浅色 夜间 日间 系统',
  },
  {
    anchorId: 'appearance-palette',
    tab: 'appearance',
    tabLabel: '外观',
    title: '界面配色方案',
    desc: '晴海钴蓝、玫瑰松木、暮森护眼、暗房琥珀四套低饱和色板',
    keywords: 'palette cobalt rose everforest amber 色板 配色 钴蓝 琥珀 护眼',
  },
  {
    anchorId: 'appearance-font',
    tab: 'appearance',
    tabLabel: '外观',
    title: '字幕字体',
    desc: '核对台与 Diff 视图的日语字体切换（黑体 / 明朝体）',
    keywords: 'font sans mincho japanese cue 字体 明朝 黑体 日语 字幕',
  },

  // ── 转写与语音 · 转写引擎 ──
  {
    anchorId: 'engines-overview',
    tab: 'engines',
    tabLabel: '转写引擎',
    title: '本机推理与模型占用总览',
    desc: '已下载权重磁盘占用、可用引擎数量与默认保存目录',
    keywords: 'overview disk usage model dir 总览 占用 权重 目录',
  },
  {
    anchorId: 'engines-main',
    tab: 'engines',
    tabLabel: '转写引擎',
    title: '日语主力引擎（Anime Whisper / Qwen3-ASR）',
    desc: '日语影视主力模型下载、启用开关与精度参数',
    keywords: 'whisper qwen anime asr japanese 日语 主力 引擎 模型 下载',
  },
  {
    anchorId: 'engines-vad',
    tab: 'engines',
    tabLabel: '转写引擎',
    title: '辅助切分与对齐权重',
    desc: 'WhisperSeg 语音分段与 Qwen3-ForcedAligner-0.6B 字级对齐',
    keywords: 'vad whisperseg forcedaligner aligner 切分 对齐 辅助权重',
  },
  {
    anchorId: 'engines-zh',
    tab: 'engines',
    tabLabel: '转写引擎',
    title: '中文识别引擎（FireRedASR2-AED）',
    desc: '可选装中文普通话与方言 ONNX CPU 模型',
    keywords: 'firered fireredasr2 chinese mandarin 中文 引擎 onnx',
  },
  {
    anchorId: 'engines-en',
    tab: 'engines',
    tabLabel: '转写引擎',
    title: '英语与欧洲多语引擎（TranscribePsy2-0.6B）',
    desc: '可选装英语及欧洲多语种 ONNX CPU 模型',
    keywords: 'transcribepsy2 parakeet tdt english europe multi 英语 多语 欧洲 引擎',
  },

  // ── 转写与语音 · 朗读与音色 ──
  {
    anchorId: 'voice-model',
    tab: 'voice',
    tabLabel: '朗读与音色',
    title: 'OmniVoice 音色克隆模型',
    desc: '本机语音克隆推理模型权重下载、状态校验与释放',
    keywords: 'omnivoice clone voice model weight 音色 克隆 模型 下载',
  },
  {
    anchorId: 'voice-prefs',
    tab: 'voice',
    tabLabel: '朗读与音色',
    title: '朗读偏好与默认音色',
    desc: '试听默认语音（系统 TTS / 克隆音色）、语速与音色目录',
    keywords: 'tts speech rate voice pref 朗读 语速 试听 默认音色',
  },
  {
    anchorId: 'voice-library',
    tab: 'voice',
    tabLabel: '朗读与音色',
    title: '克隆音色库管理',
    desc: '导入参考音频、试听、重命名或删除已保存的克隆音色',
    keywords: 'voice library clone sample audio 音色库 样本 试听 管理',
  },

  // ── 智能与扩展 · 软件内 AI ──
  {
    anchorId: 'ai-direct',
    tab: 'ai',
    tabLabel: '软件内 AI',
    title: '软件内直调与总开关',
    desc: '启用软件内 AI、配置 OpenAI 兼容服务地址与 API Key',
    keywords: 'openai api key base_url direct ai 直调 接口 密钥 服务地址',
  },
  {
    anchorId: 'ai-models',
    tab: 'ai',
    tabLabel: '软件内 AI',
    title: 'AI 模型选择与自动拉取',
    desc: '测试连接、拉取可用模型列表并指定默认模型',
    keywords: 'model deepseek gpt claude test connection 模型 拉取 测试连接',
  },
  {
    anchorId: 'ai-advanced',
    tab: 'ai',
    tabLabel: '软件内 AI',
    title: '直调高级参数（温度与并发）',
    desc: '采样温度、请求超时、批处理并发与单批句数上限',
    keywords: 'temperature timeout concurrency batch advanced 高级参数 温度 并发',
  },
  {
    anchorId: 'ai-prompts',
    tab: 'ai',
    tabLabel: '软件内 AI',
    title: '提示词模板库',
    desc: '查看与编辑锁轴润色、断句重排与双语翻译的系统提示词',
    keywords: 'prompt template polish translate reshape 提示词 模板 润色 翻译',
  },

  // ── 智能与扩展 · 本机与 Agent ──
  {
    anchorId: 'agent-external',
    tab: 'agent',
    tabLabel: '本机与 Agent',
    title: '外部 Agent 全托管（CLI + Skill）',
    desc: '安装 kikusub CLI、配置 PATH 与随包 Agent 技能包',
    keywords: 'agent skill cli path claude codex cursor 外部 托管 技能',
  },
  {
    anchorId: 'ai-local',
    tab: 'agent',
    tabLabel: '本机与 Agent',
    title: '本机模型（LM Studio）连接',
    desc: '本地 OpenAI 兼容端口探测、模型选择与手动加载/卸载',
    keywords: 'lm studio local model port load unload 本地模型 端口 加载 卸载',
  },
  {
    anchorId: 'agent-local-ctx',
    tab: 'agent',
    tabLabel: '本机与 Agent',
    title: '本机模型上下文与复制窗口',
    desc: '本机模型上下文档位与外部复制上下文前后句数',
    keywords: 'context window copy ctx 上下文 档位 句数 窗口',
  },
  {
    anchorId: 'agent-arbitrate',
    tab: 'agent',
    tabLabel: '本机与 Agent',
    title: '自动单句判定（本地模型）',
    desc: '双引擎分歧或低置信度句子自动交由本地模型二次判定',
    keywords: 'arbitrate second opinion auto local 判定 仲裁 双引擎 自动',
  },

  // ── 系统 · 路径与存储 ──
  {
    anchorId: 'env-paths',
    tab: 'storage',
    tabLabel: '路径与存储',
    title: '路径管理（模型与导出目录）',
    desc: '自定义模型权重、字幕与成片默认输出路径及内部数据位置',
    keywords: 'path dir folder models export output 路径 目录 模型 导出',
  },
  {
    anchorId: 'env-storage',
    tab: 'storage',
    tabLabel: '路径与存储',
    title: '存储占用与缓存清理',
    desc: '查看各分类磁盘占用，按需清理可重建缓存或临时文件',
    keywords: 'storage disk cache clean bytes 存储 占用 磁盘 清理 缓存',
  },

  // ── 系统 · 环境与诊断 ──
  {
    anchorId: 'env-runtime',
    tab: 'env',
    tabLabel: '环境与诊断',
    title: '运行环境与硬件资源',
    desc: 'Apple Silicon 硬件加速、内存与模型释放、Python 与 ffmpeg 状态',
    keywords: 'hardware mps metal python ffmpeg memory ram 硬件 加速 内存 环境',
  },
  {
    anchorId: 'env-logs',
    tab: 'env',
    tabLabel: '环境与诊断',
    title: '运行日志与诊断包',
    desc: '查看异常堆栈、复制精简诊断信息或导出完整排障压缩包',
    keywords: 'log diagnostics error stack export 日志 诊断 报错 导出',
  },
];

export function filterSettingsSearch(query: string): SettingsSearchItem[] {
  const q = query.trim().toLowerCase();
  if (!q) return [];
  const tokens = q.split(/\s+/).filter(Boolean);
  if (!tokens.length) return [];

  const scored: Array<{ item: SettingsSearchItem; score: number; index: number }> = [];
  for (let i = 0; i < SETTINGS_SEARCH_INDEX.length; i += 1) {
    const item = SETTINGS_SEARCH_INDEX[i];
    const title = item.title.toLowerCase();
    const desc = item.desc.toLowerCase();
    const keywords = item.keywords.toLowerCase();
    const tabLabel = item.tabLabel.toLowerCase();
    const hay = `${title} ${desc} ${keywords} ${tabLabel}`;

    if (!tokens.every((t) => hay.includes(t))) continue;

    let score = 0;
    if (title === q) score += 100;
    else if (title.startsWith(q)) score += 60;
    else if (title.includes(q)) score += 30;

    for (const t of tokens) {
      if (title.includes(t)) score += 20;
      if (keywords.includes(t)) score += 10;
      if (tabLabel.includes(t)) score += 8;
      if (desc.includes(t)) score += 4;
    }

    scored.push({ item, score, index: i });
  }

  scored.sort((a, b) => b.score - a.score || a.index - b.index);
  return scored.map((entry) => entry.item);
}
