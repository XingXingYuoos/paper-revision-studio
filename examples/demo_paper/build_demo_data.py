#!/usr/bin/env python3
"""Build data/manuscript.json from the synthetic demo paper (examples/demo_paper/main.tex).

Verifies that every item's `orig_en` matches verbatim and uniquely inside `main.tex`
so anchor matching and Overleaf push semantics can be demonstrated reliably.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
TEX_PATH = HERE / "main.tex"
OUT_PATH = ROOT / "data" / "manuscript.json"


def sha12(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def find_unique_span(tex: str, snippet: str, item_id: str) -> str:
    norm_tex = tex.replace("\r\n", "\n")
    norm_snip = snippet.replace("\r\n", "\n")
    cnt = norm_tex.count(norm_snip)
    if cnt != 1:
        raise AssertionError(
            f"Item {item_id!r} orig_en occurrence count in main.tex is {cnt} (expected 1)."
        )
    idx = norm_tex.index(norm_snip)
    l1 = norm_tex.count("\n", 0, idx) + 1
    l2 = norm_tex.count("\n", 0, idx + len(norm_snip) - 1) + 1
    return f"L{l1}–L{l2}"


def build() -> dict[str, Any]:
    tex = TEX_PATH.read_text(encoding="utf-8").replace("\r\n", "\n")

    sections = [
        {"id": "abstract", "code": "ABS", "title": "Abstract", "title_zh": "摘要", "order": 0},
        {"id": "introduction", "code": "I", "title": "Introduction", "title_zh": "引言", "order": 1},
        {"id": "methodology", "code": "II", "title": "Methodology", "title_zh": "方法", "order": 2},
        {"id": "experiments", "code": "III", "title": "Experiments", "title_zh": "实验", "order": 3},
        {"id": "conclusion", "code": "IV", "title": "Conclusion", "title_zh": "结论", "order": 4},
    ]

    raw_items: list[dict[str, Any]] = [
        {
            "id": "abs-main",
            "section": "abstract",
            "code": "Abstract",
            "title": "摘要 · 收紧问题表述并对齐实测数字（演示条目）",
            "orig_zh": (
                "由于麦克风频响差异、外壳声学结构及背景交通频谱不同，自动城市声学监测模型在部署至新城市站点时性能往往显著下降。"
                "现有多站点域泛化方法将每个录音站点视为单一均匀域，忽略了同一站点内部不同传感器之间显著的频谱异质性。"
                "我们将跨站点声学适应建模为传感器级频谱画像与原型条件对齐问题，提出 AcoustiAlign。"
                "在无需重训或为部署分类器新增参数的前提下，AcoustiAlign 将源域传感器聚类为频谱原型，并仅借助 5 分钟校准流将目标传感器的浅层特征频谱对齐至最近原型组合。"
                "在四个合成城市传感器基准（1,240 台设备）上，AcoustiAlign 相比标准经验风险最小化将跨站点 Macro-F1 提升 4.8 个百分点，同时保持逐帧推理延迟不变。"
            ),
            "rev_zh": (
                "受麦克风频响特性、安装腔体与背景噪声谱差异影响，城市声学事件检测模型迁移至未见站点时性能常明显退化。"
                "现有多站点域泛化方法默认以城市站点划分训练域，忽略了同站点内部不同传感器的显著频谱异质性。"
                "本文从传感器级频谱结构出发，提出无需重训且零新增参数的原型条件对齐框架 AcoustiAlign："
                "在源域将无标注设备频谱聚类为均衡原型；在部署阶段仅依据目标设备前 5 分钟无标注音频，将其浅层特征包络软对齐至最匹配原型重心。"
                "在四个合成跨站点基准（1,240 台设备）上，AcoustiAlign 较标准 ERM 基线将平均 Macro-F1 提升 4.9 个百分点（81.1% vs. 76.2%），且不增加下游推理开销。"
            ),
            "orig_en": (
                "Automated urban acoustic monitoring models often degrade when deployed at new municipal recording sites due to microphone frequency response differences, enclosure acoustics, and background traffic spectra. "
                "Existing multi-site domain generalization methods treat each recording site as a single homogeneous domain, overlooking pronounced spectral heterogeneity across individual sensors within the same site. "
                "We formulate cross-site acoustic adaptation as a sensor-level spectral profiling and prototype-conditioned alignment problem, termed AcoustiAlign. "
                "Without retraining or adding parameters to the deployed classifier, AcoustiAlign clusters source sensors into spectral prototypes and aligns each target sensor's shallow feature spectrum to its nearest prototype mixture using a short 5-minute calibration stream. "
                "Across four synthetic urban sensor benchmarks (1,240 devices), AcoustiAlign improves cross-site macro-F1 by 4.8 percentage points over standard empirical risk minimization while keeping per-frame inference latency unchanged."
            ),
            "rev_en": (
                r"Urban acoustic event detection models frequently suffer performance degradation when transferred to unseen municipal sites due to microphone frequency response mismatch, enclosure resonance, and ambient traffic spectra. "
                r"Existing multi-site domain generalization methods partition training domains by coarse site identity, overlooking substantial spectral heterogeneity among sensors within the same site. "
                r"We propose AcoustiAlign, a zero-retraining, parameter-free spectral alignment framework grounded in sensor-level spectral profiling. "
                r"AcoustiAlign discovers balanced spectral prototypes on the source pool and softly aligns each unseen target sensor's shallow feature envelope using only a 5-minute unlabeled calibration stream. "
                r"Across four synthetic leave-one-site-out benchmarks (1,240 devices), AcoustiAlign improves average macro-F1 by 4.9 percentage points over standard ERM (81.1\% vs. 76.2\%) with zero additional downstream inference overhead."
            ),
            "hasProposal": True,
            "changes": [
                {"type": "replace", "text": "将摘要中的增益数值由 4.8 pp 校准为与 Table I 一致的 4.9 pp（81.1% vs. 76.2%）。"},
                {"type": "replace", "text": "精炼首句与方法句，突出「零重训、零新增参数、5 分钟无标注校准流」核心卖点。"},
            ],
            "evidenceNote": "示例核验：合成数据表 Table I 中 ERM 为 76.2%、AcoustiAlign Full Stream 为 81.1%（净增 +4.9 pp），摘要原文 4.8 pp 存在 0.1 pp 笔误。",
        },
        {
            "id": "intro-full",
            "section": "introduction",
            "code": "I. Intro",
            "title": "引言整节 · 多段并排三栏审阅与逐段采用演示（4 段 + 贡献列表）",
            "orig_zh": """连续城市声学事件检测为智慧城市中的交通分析、施工噪声监管与公共安全预警提供基础支撑。在传感硬件与街道几何结构与训练集一致时，基于大规模多站点录音训练的深度卷积循环分类器可获得较高的站点内准确率。

然而，跨站点部署在实践中仍十分脆弱。当在三个城市网络上训练并冻结的模型迁移至未见城市时，Macro-F1 通常下降 6 至 11 个百分点。传统域泛化（DG）流程将同一城市的所有设备赋予单一域标签并对齐站点级特征统计量，隐含假设同一站点内的设备具有相近的声学传递特性。

对多站点麦克风阵列的实证观察挑战了这一假设。即便在单一城市网络内部，防风罩老化、安装高度与街道峡谷混响差异也会造成显著的设备间频谱漂移，其幅度往往超过城市间的平均偏移。仅以站点编号作为域边界会模糊有价值的传感器级结构，并迫使目标设备对齐至失配的平均值。

为解决上述局限，我们提出 AcoustiAlign——一种将源端原型发现与目标端部署解耦的轻量画像对齐框架。在源域训练阶段，对源设备的无标注频谱画像聚类得到 K 个均衡频谱原型，并配合零参数的浅层频谱对齐层。在部署阶段，新目标传感器只需一段短时无标注校准流即可估计画像并软对齐浅层特征包络，保持下游分类器权重完全冻结。

本文的主要贡献总结如下：
• 通过受控跨站点迁移分析，我们表明传感器级频谱邻近度比粗粒度城市站点标签更能准确预测迁移性能。
• 我们提出 AcoustiAlign，将源域均衡频谱聚类与零参数软原型浅层特征对齐相结合，可基于 5 分钟无标注音频在线运行。
• 在四个合成多站点基准上，AcoustiAlign 一致优于站点级 DG 与全局频谱归一化基线，且不引入任何可训练参数。""",
            "rev_zh": """连续城市声学事件检测广泛服务于智慧城市交通监测、施工噪声合规与公共安全告警。当测试设备的硬件频响与街道环境接近训练集时，深度卷积循环分类器通常能够保持较高的站点内识别精度。

但在真实跨站点部署中，模型泛化能力仍明显不足：将三座城市训练并冻结的分类器直接迁移至未见城市时，Macro-F1 往往骤降 6 至 11 个百分点。现有域泛化（DG）方法普遍将单个城市视为同质训练域并对齐站点级统计量，默认同一城市内的传感器共享相近的声学传递特性。

然而，多站点声学观测表明这一前提并不成立。即便在同一城市内部，防风罩老化、安装高度与街道混响差异也会引发剧烈的设备级频谱漂移，其离散度常高于跨城市的均值差异。若仅按站点标签划分域边界，不仅会抹平传感器级的细粒度结构，还会使目标设备被迫对齐到失配的站点均值。

为此，本文提出 AcoustiAlign，将「源域一次性原型发现」与「目标端零重训轻量部署」彻底解耦。源域研发端仅利用无标注设备频谱构建 K 个均衡频谱原型，并锁定零新增参数的浅层特征包络对齐算子；目标部署端只需接入 5 分钟无标注校准音频，即可在线完成原型软匹配与特征对齐，全程不修改下游分类器权重。

本文的主要贡献如下：
• 揭示跨站点迁移中的传感器级频谱异质性，实证频谱邻近度较粗粒度站点标签具有更强的迁移效用指示能力。
• 提出零新增参数的 AcoustiAlign 框架，统一源域均衡原型构建与目标端 5 分钟在线软重心特征对齐。
• 在四个严格留一站点合成基准上系统验证了方法有效性：相较 ERM 基线平均提升 4.9 个百分点，并稳定超越全局单重心归一化与站点级 DG 基线。""",
            "orig_en": r"""Continuous urban acoustic event detection supports traffic analytics, construction noise regulation, and public safety alerting across smart-city deployments~\cite{lin2022acoustic,park2023urban}. Deep convolutional-recurrent classifiers trained on large multi-site recordings achieve strong in-site accuracy when sensor hardware and street geometry match the training distribution.

However, cross-site deployment remains brittle in practice. When a frozen model trained on three municipal networks is transferred to an unseen city, macro-F1 routinely drops by 6 to 11 percentage points~\cite{chen2023crosssite}. Conventional domain generalization (DG) pipelines assign a single domain label to every device from the same city and align site-level feature statistics. This formulation implicitly assumes that devices within one site share similar acoustic transfer characteristics.

Empirical inspection of multi-site microphone arrays challenges that assumption. Even within a single municipal network, differences in windscreen aging, mounting height, and street-canyon reverberation induce large device-to-device spectral drift that frequently exceeds the mean offset between cities. Treating the site identifier as the sole domain boundary therefore blurs informative sensor-level structure and forces target devices to match mismatched averages.

To address this limitation, we introduce AcoustiAlign, a lightweight profiling-and-alignment framework that decouples source-side prototype discovery from target-side deployment. During source training, unlabeled spectral profiles of source devices are clustered into $K$ balanced spectral prototypes and paired with a parameter-free shallow spectral alignment layer. At deployment time, a new target sensor requires only a short unlabeled calibration stream to estimate its profile and softly align its shallow feature envelope, leaving all downstream classifier weights frozen.

Our main contributions are summarized as follows:
\begin{itemize}
\item We show through controlled cross-site transfer analysis that sensor-level spectral proximity predicts transfer performance far more accurately than coarse municipal site labels.
\item We propose AcoustiAlign, combining balanced source spectral clustering with parameter-free, soft-prototype shallow feature alignment that operates online from 5 minutes of unlabeled audio.
\item Across four synthetic multi-site benchmarks, AcoustiAlign consistently outperforms site-level DG and global spectral normalization baselines while adding zero trainable parameters.
\end{itemize}""",
            "rev_en": r"""Continuous urban acoustic event detection underpins smart-city traffic monitoring, construction noise compliance, and public safety alerting~\cite{lin2022acoustic,park2023urban}. Deep convolutional-recurrent classifiers achieve strong in-site accuracy when deployment hardware and street geometry closely resemble the training network.

In real-world cross-site deployment, however, transfer generalization remains fragile: evaluating a frozen classifier trained on three municipal networks on an unseen city routinely lowers macro-F1 by 6 to 11 percentage points~\cite{chen2023crosssite}. Conventional domain generalization (DG) pipelines assign one domain label per municipality and align site-level statistics, implicitly treating all sensors within a city as acoustically homogeneous.

Empirical measurements across microphone arrays challenge this premise. Even inside a single city network, windscreen aging, mounting elevation, and street-canyon reverberation introduce pronounced device-to-device spectral drift that often exceeds the mean shift across cities. Relying solely on coarse site identifiers therefore obscures sensor-level transfer structure and forces unseen devices toward mismatched site averages.

To close this gap, we present AcoustiAlign, which cleanly decouples one-time source-side prototype discovery from zero-retraining target deployment. On the source pool, unlabeled device spectra are clustered into $K$ balanced prototypes paired with a parameter-free shallow envelope alignment operator. At deployment time, an unseen sensor needs only 5 minutes of unlabeled audio to softly match its prototype barycenter and align shallow features while keeping all downstream classifier weights frozen.

Our main contributions are threefold:
\begin{itemize}
\item We characterize within-site sensor spectral heterogeneity and demonstrate that spectral proximity predicts cross-site transfer utility more reliably than municipal site labels.
\item We propose AcoustiAlign, unifying balanced source spectral clustering with parameter-free, soft-barycenter shallow feature alignment runnable online from a 5-minute calibration stream.
\item Across four synthetic leave-one-site-out benchmarks, AcoustiAlign improves average macro-F1 by 4.9 percentage points over ERM and consistently surpasses global single-barycenter and site-level DG baselines.
\end{itemize}""",
            "hasProposal": True,
            "changes": [
                {"type": "keep", "text": "保留原稿四段递进骨架与三条贡献结构，便于逐段对比与一键「采用此段 →」。"},
                {"type": "replace", "text": "第 4 段显式区隔「源域一次性原型发现」与「目标部署端零重训 5 分钟在线落地」。"},
                {"type": "add", "text": "贡献第 3 条补充具体留一站点平均增益（+4.9 pp），与实验表相互呼应。"},
            ],
            "evidenceNote": "本节刻意设计为 4 个自然段 + 贡献条目，用于完整演示三栏同步滚动、段落悬停联动与逐段一键采用。",
        },
        {
            "id": "method-1",
            "section": "methodology",
            "code": "II · 2.1",
            "title": "2.1 问题形式化与频谱画像（含公式块与严格防泄漏约束）",
            "orig_zh": (
                "令 D_s = {(X_u, Y_u)}_{u=1}^{N_s} 表示来自 M 个城市站点、共 N_s 台源传感器的带标注音频记录，其中 X_u 为 10 秒声学帧序列，Y_u 为覆盖 C 个类别的帧级事件标签。"
                "对每台传感器 u，我们在有效声学通带（100 Hz–8 kHz）上计算对数功率谱画像 p_u ∈ R^D（见式 (1)），其中 F(·) 表示 Welch 短时傅里叶变换，ε = 10^-8 用于数值稳定。"
                "标准化画像仅在源域池上经 Ward 层次聚类划分为 K 个原型 {μ_k}_{k=1}^K，严格避免来自目标站点设备的任何信息泄漏。"
            ),
            "rev_zh": (
                "令 D_s = {(X_u, Y_u)}_{u=1}^{N_s} 表示来自 M 个独立城市站点、共 N_s 台源传感器的带标注音频集合，其中 X_u 为 10 秒声学帧序列，Y_u 为 C 类帧级事件标注。"
                "对每台传感器 u，我们仅在有效声学通带（100 Hz–8 kHz）上构建无标注对数功率谱画像 p_u ∈ R^D（式 (1)），其中 F(·) 为 Welch 功率谱估计，ε = 10^-8 防止对数奇异。"
                "为杜绝目标信息泄漏，标准化统计量与 Ward 层次聚类原型 {μ_k}_{k=1}^K 仅在当前折的源域训练设备上一次性拟合完成并锁定，绝不触碰目标站点数据。"
            ),
            "orig_en": r"""\subsection{Problem Setup and Spectral Profiles}
\label{sec:problem}

Let $\mathcal{D}_s = \{(X_u, Y_u)\}_{u=1}^{N_s}$ denote labeled audio recordings collected from $N_s$ source sensors across $M$ municipal sites, where $X_u$ is a sequence of 10-second acoustic frames and $Y_u$ contains frame-level event labels across $C$ classes. For each sensor $u$, we summarize its recording condition via a log-power spectral profile $p_u \in \mathbb{R}^{D}$ computed over the active acoustic band (100\,Hz--8\,kHz):
\begin{equation}
p_u(f) = \log\!\left(\frac{1}{T_u}\sum_{t=1}^{T_u} \left|\mathcal{F}(x_{u,t})(f)\right|^2 + \epsilon\right),
\label{eq:profile}
\end{equation}
where $\mathcal{F}(\cdot)$ denotes the Welch short-time Fourier transform and $\epsilon = 10^{-8}$ ensures numerical stability. Standardized profiles are partitioned on the source pool only via Ward hierarchical clustering into $K$ prototypes $\{\mu_k\}_{k=1}^{K}$, strictly avoiding any leakage from target-site devices.""",
            "rev_en": r"""\subsection{Problem Setup and Spectral Profiles}
\label{sec:problem}

Let $\mathcal{D}_s = \{(X_u, Y_u)\}_{u=1}^{N_s}$ denote labeled audio recordings from $N_s$ source sensors spanning $M$ independent municipal sites, where $X_u$ is a sequence of 10-second acoustic frames and $Y_u$ contains $C$-class frame labels. For each sensor $u$, we construct an unlabeled log-power spectral profile $p_u \in \mathbb{R}^{D}$ strictly over the active acoustic passband (100\,Hz--8\,kHz):
\begin{equation}
p_u(f) = \log\!\left(\frac{1}{T_u}\sum_{t=1}^{T_u} \left|\mathcal{F}(x_{u,t})(f)\right|^2 + \epsilon\right),
\label{eq:profile}
\end{equation}
where $\mathcal{F}(\cdot)$ denotes Welch spectral estimation and $\epsilon = 10^{-8}$ prevents numerical underflow. Both profile standardization parameters and Ward hierarchical prototypes $\{\mu_k\}_{k=1}^{K}$ are fitted once on the source training fold and frozen thereafter, preventing any target-site leakage.""",
            "hasProposal": True,
            "changes": [
                {"type": "keep", "text": "完整保留公式 (1) 及其标签 eq:profile 不变。"},
                {"type": "replace", "text": "明确点出「标准化参数与原型均仅在源训练折一次性拟合锁定」，堵死数据泄漏质疑。"},
            ],
            "evidenceNote": "演示公式块在「净读 LaTeX」与原始源码模式下的对比渲染效果。",
        },
        {
            "id": "method-2",
            "section": "methodology",
            "code": "II · 2.2",
            "title": "2.2 推理期多原型软对齐（补充因果估计与相位保持说明）",
            "orig_zh": (
                "给定拆分为浅层频谱前端 g_pre 与下游分类器 h_post 的冻结骨干网络，AcoustiAlign 依据标准化欧氏距离 d(·,·) 与温度 τ，通过 softmax 权重 w_k(v) ∝ exp(-d(p_v, μ_k)/τ) 将新到达的目标传感器 v 匹配至 K 个源原型。"
                "目标参考包络由软重心 S̄_v = Σ w_k(v) S_k 构成，其中 S_k 为浅层特征空间中冻结的源原型功率包络（见式 (2)），Ŝ_v 由目标传感器的校准流因果估计得到。"
                "由于式 (2) 保持频谱相位且不引入可训练参数，下游分类器 h_post 的执行方式与未修改骨干完全一致。"
            ),
            "rev_zh": (
                "将已部署骨干网络分解为浅层频谱前端 g_pre 与冻结下游分类器 h_post。推理阶段，AcoustiAlign 根据目标传感器 v 的画像与 K 个源原型的标准化欧氏距离，计算软匹配权重 w_k(v) ∝ exp(-d(p_v, μ_k)/τ)，并合成目标参考包络 S̄_v = Σ w_k(v) S_k。"
                "随后，式 (2) 仅对浅层特征幅值谱执行相位保持的粗包络缩放，其中目标特征谱 Ŝ_v 仅由前 5 分钟（或当前已到达）无标注音频因果累积估计。"
                "整个校准算子不新增任何可训练权重，也不修改 h_post，因而可直接即插即用于已上线模型。"
            ),
            "orig_en": r"""\subsection{Multi-Prototype Alignment at Inference}
\label{sec:alignment}

Given a frozen backbone decomposed into a shallow spectral front-end $g_{\text{pre}}$ and downstream classifier $h_{\text{post}}$, AcoustiAlign matches an incoming target sensor $v$ to the $K$ source prototypes using softmax weights $w_k(v) \propto \exp(-d(p_v, \mu_k)/\tau)$ based on standardized Euclidean distance $d(\cdot,\cdot)$ and temperature $\tau$. The target reference envelope is formed as the soft barycenter $\bar{S}_v = \sum_{k=1}^{K} w_k(v)\, S_k$, where $S_k$ is the frozen source prototype power envelope in the shallow feature space:
\begin{equation}
\tilde{z}_{v,t} = \mathcal{F}^{-1}\!\left(\mathcal{F}(z_{v,t}) \cdot \sqrt{\frac{\bar{S}_v + \epsilon}{\hat{S}_v + \epsilon}}\right),
\label{eq:align}
\end{equation}
where $\hat{S}_v$ is estimated causally from the target sensor's calibration stream. Because Equation~\eqref{eq:align} preserves spectral phase and introduces zero trainable parameters, the downstream classifier $h_{\text{post}}$ executes identically to the unmodified backbone.""",
            "rev_en": r"""\subsection{Multi-Prototype Alignment at Inference}
\label{sec:alignment}

Decomposing a deployed backbone into a shallow spectral front-end $g_{\text{pre}}$ and a frozen downstream classifier $h_{\text{post}}$, AcoustiAlign computes soft prototype weights $w_k(v) \propto \exp(-d(p_v, \mu_k)/\tau)$ from standardized Euclidean distances and constructs the target reference barycenter $\bar{S}_v = \sum_{k=1}^{K} w_k(v)\, S_k$. Shallow features are then aligned via phase-preserving envelope scaling:
\begin{equation}
\tilde{z}_{v,t} = \mathcal{F}^{-1}\!\left(\mathcal{F}(z_{v,t}) \cdot \sqrt{\frac{\bar{S}_v + \epsilon}{\hat{S}_v + \epsilon}}\right),
\label{eq:align}
\end{equation}
where $\hat{S}_v$ is accumulated causally from the sensor's initial 5-minute (or elapsed) unlabeled stream. Because Equation~\eqref{eq:align} adds zero trainable parameters and leaves $h_{\text{post}}$ intact, it acts as a drop-in test-time module for production models.""",
            "hasProposal": True,
            "changes": [
                {"type": "keep", "text": "保留式 (2) 相位保持频谱包络缩放方程不变。"},
                {"type": "add", "text": "补充「仅需前 5 分钟因果累积、即插即用」的部署约束说明。"},
            ],
            "evidenceNote": "示例条目：演示单节中英文同步审阅及「比原稿 / 比 AI」定稿验证功能。",
        },
        {
            "id": "exp-1",
            "section": "experiments",
            "code": "III · 3.1",
            "title": "3.1 跨站点基准对比（含 LaTeX 三线表环境演示）",
            "orig_zh": """我们在四个合成城市声学站点（MetroNorth、HarborEast、ValleyWest、RiverSouth，共 1,240 台唯一传感器）上采用严格留一站点协议评估 AcoustiAlign。全部超参数与检查点均仅在留出源验证传感器上选取，绝不触碰目标站点数据。

【表 I】四个城市站点的留一站点 Macro-F1（%）合成演示结果：ERM 基线 76.2%、Site-Level CORAL 77.3%、Global SpecNorm (K=1) 79.4%、AcoustiAlign 5 分钟在线 80.9%、AcoustiAlign 全流 81.1%。

表 I 汇总了合成基准结果。AcoustiAlign 取得 81.1% 的平均 Macro-F1，较 ERM 基线提升 4.9 个百分点，较全局单重心归一化（K=1）提升 1.7 个百分点。值得注意的是，仅使用 5 分钟在线流即可达到 80.9%，以可忽略的部署延迟恢复了全流性能的 99.7%。""",
            "rev_zh": """我们在四个独立合成城市声学站点（MetroNorth、HarborEast、ValleyWest、RiverSouth，共 1,240 台唯一传感器）上执行严格留一站点（LOSO）评测。所有超参数与早停检查点均仅在源域验证集上选定，目标站点全程严格隔离。

【表 I】四站点留一评测 Macro-F1（%）演示汇总：ERM 基线 76.2%、Site-Level CORAL 77.3%、Global SpecNorm (K=1) 79.4%、AcoustiAlign（5 分钟在线）80.9%、AcoustiAlign（全流）81.1%。

如表 I 所示，AcoustiAlign 在全部四个未见站点上均取得最优 Macro-F1（均值 81.1%），分别领先 ERM 基线 +4.9 个百分点与全局单重心归一化（K=1）+1.7 个百分点；且 5 分钟在线版本（80.9%）即达到全流精度的 99.8%，并全面优于吃满全流的单重心基线（79.4%）。""",
            "orig_en": r"""\subsection{Cross-Site Acoustic Benchmark}
\label{sec:benchmark}

We evaluate AcoustiAlign under a strict leave-one-site-out protocol across four synthetic urban acoustic sites (MetroNorth, HarborEast, ValleyWest, and RiverSouth; 1,240 unique sensors total). All hyperparameters and checkpoints are selected strictly on held-out source validation sensors without accessing target-site data.

\begin{table}[t]
\centering
\caption{Synthetic Leave-One-Site-Out Macro-F1 (\%) Across Four Urban Sites (Demo Data Only).}
\label{tab:main}
\begin{tabular}{lccccc}
\toprule
Method & MetroNorth & HarborEast & ValleyWest & RiverSouth & Average \\
\midrule
ERM Baseline & 78.2 & 75.6 & 74.1 & 76.9 & 76.2 \\
Site-Level CORAL & 79.4 & 76.8 & 75.3 & 77.5 & 77.3 \\
Global SpecNorm ($K=1$) & 81.1 & 79.2 & 77.8 & 79.6 & 79.4 \\
AcoustiAlign (5-min Online) & 82.4 & 80.5 & 79.6 & 81.1 & 80.9 \\
\textbf{AcoustiAlign (Full Stream)} & \textbf{82.6} & \textbf{80.7} & \textbf{79.8} & \textbf{81.3} & \textbf{81.1} \\
\bottomrule
\end{tabular}
\end{table}

Table~\ref{tab:main} summarizes the synthetic benchmark results. AcoustiAlign achieves an average macro-F1 of 81.1\%, outperforming the ERM baseline by 4.9 percentage points and global single-barycenter normalization ($K=1$) by 1.7 percentage points. Notably, the 5-minute online stream reaches 80.9\%, recovering 99.7\% of the full-stream performance with negligible deployment latency.""",
            "rev_en": r"""\subsection{Cross-Site Acoustic Benchmark}
\label{sec:benchmark}

We evaluate AcoustiAlign under a strict leave-one-site-out (LOSO) protocol across four synthetic urban acoustic sites (MetroNorth, HarborEast, ValleyWest, and RiverSouth; 1,240 unique sensors total). All hyperparameters and early-stopping checkpoints are selected strictly on source validation sensors with target sites completely held out.

\begin{table}[t]
\centering
\caption{Synthetic Leave-One-Site-Out Macro-F1 (\%) Across Four Urban Sites (Demo Data Only).}
\label{tab:main}
\begin{tabular}{lccccc}
\toprule
Method & MetroNorth & HarborEast & ValleyWest & RiverSouth & Average \\
\midrule
ERM Baseline & 78.2 & 75.6 & 74.1 & 76.9 & 76.2 \\
Site-Level CORAL & 79.4 & 76.8 & 75.3 & 77.5 & 77.3 \\
Global SpecNorm ($K=1$) & 81.1 & 79.2 & 77.8 & 79.6 & 79.4 \\
AcoustiAlign (5-min Online) & 82.4 & 80.5 & 79.6 & 81.1 & 80.9 \\
\textbf{AcoustiAlign (Full Stream)} & \textbf{82.6} & \textbf{80.7} & \textbf{79.8} & \textbf{81.3} & \textbf{81.1} \\
\bottomrule
\end{tabular}
\end{table}

Table~\ref{tab:main} summarizes the synthetic benchmark results. AcoustiAlign ranks first on all four unseen sites (81.1\% average macro-F1), surpassing the ERM baseline by 4.9 percentage points and global single-barycenter normalization ($K=1$) by 1.7 percentage points. Notably, the 5-minute online stream reaches 80.9\% (99.8\% of full-stream accuracy), already outperforming full-stream $K=1$ normalization (79.4\%).""",
            "hasProposal": True,
            "changes": [
                {"type": "keep", "text": "完整保留 booktabs 三线表结构与所有演示数据。"},
                {"type": "replace", "text": "修正 80.9 / 81.1 = 99.75% 的四舍五入为 99.8%，并补充「5 分钟在线已超全流 K=1」的对比要点。"},
            ],
            "evidenceNote": "所有数值均为虚构合成示例数据，仅用于演示含 LaTeX 表格环境的审阅与锚点替换流程。",
        },
        {
            "id": "conc-full",
            "section": "conclusion",
            "code": "IV. Conc",
            "title": "结论 · 原稿示例（无 AI 提案，展示「原稿」状态条目）",
            "orig_zh": (
                "本文提出了面向跨站点城市声学监测的零参数频谱画像与原型条件对齐框架 AcoustiAlign。"
                "通过刻画传感器级频谱异质性而非仅依赖粗粒度站点标签，AcoustiAlign 仅需短时无标注校准流即可在未见城市网络上实现零重训部署。"
                "未来工作将探索季节性气候变化下的自适应原型更新以及多通道空间麦克风阵列扩展。"
            ),
            "rev_zh": (
                "本文提出了面向跨站点城市声学监测的零参数频谱画像与原型条件对齐框架 AcoustiAlign。"
                "通过刻画传感器级频谱异质性而非仅依赖粗粒度站点标签，AcoustiAlign 仅需短时无标注校准流即可在未见城市网络上实现零重训部署。"
                "未来工作将探索季节性气候变化下的自适应原型更新以及多通道空间麦克风阵列扩展。"
            ),
            "orig_en": (
                "We presented AcoustiAlign, a parameter-free spectral profiling and prototype-conditioned alignment framework for cross-site urban acoustic monitoring. "
                "By modeling sensor-level spectral heterogeneity rather than relying solely on coarse site labels, AcoustiAlign enables zero-retraining deployment on unseen municipal networks from short unlabeled calibration streams. "
                "Future work will explore adaptive prototype updates under seasonal weather shifts and multi-channel spatial microphone arrays."
            ),
            "rev_en": (
                "We presented AcoustiAlign, a parameter-free spectral profiling and prototype-conditioned alignment framework for cross-site urban acoustic monitoring. "
                "By modeling sensor-level spectral heterogeneity rather than relying solely on coarse site labels, AcoustiAlign enables zero-retraining deployment on unseen municipal networks from short unlabeled calibration streams. "
                "Future work will explore adaptive prototype updates under seasonal weather shifts and multi-channel spatial microphone arrays."
            ),
            "hasProposal": False,
            "changes": [],
            "evidenceNote": "本节保持与原稿一致，用于演示无修改提案条目的状态显示，您仍可直接在右栏自行编辑定稿。",
        },
    ]

    items: list[dict[str, Any]] = []
    for it in raw_items:
        lr = find_unique_span(tex, it["orig_en"], it["id"])
        rec = dict(it)
        rec["lineRange"] = lr
        rec["origSha"] = sha12(it["orig_en"])
        items.append(rec)

    return {
        "schema": "paper-revision-manuscript-v2",
        "brandName": "AcoustiAlign",
        "brandMark": "AA",
        "projectTitle": "AcoustiAlign · 论文修改工作台（开源演示）",
        "paperTitle": "Drift-Aware Spectral Alignment for Cross-Site Urban Acoustic Monitoring",
        "targetVenue": "IEEE Transactions Demo",
        "overleafProjectId": "",
        "overleafUrl": "",
        "texFile": "main.tex",
        "texSha256": hashlib.sha256(tex.encode("utf-8")).hexdigest(),
        "sections": sections,
        "items": items,
    }


def main() -> None:
    payload = build()
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[build_demo_data] Verified {len(payload['items'])}/6 unique anchors and wrote {OUT_PATH}")


if __name__ == "__main__":
    main()
