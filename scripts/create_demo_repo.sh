#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
DEMO_DIR="${ROOT_DIR}/demo-notes"

WITH_DIRTY=1
if [[ "${1:-}" == "--clean" ]]; then
  WITH_DIRTY=0
fi

rm -rf "${DEMO_DIR}"
mkdir -p "${DEMO_DIR}"

cd "${DEMO_DIR}"
git init -b main >/dev/null
git config user.name "Kernel Researcher"
git config user.email "researcher@example.com"

# Commit 1: initial outline
cat > linux-kernel-architecture.md <<'EOF'
# Linux 内核架构研究大纲

> 通过多轮与 AI 对话逐步深入 Linux 内核核心子系统，使用 Git 追踪每次知识增量。

## 1. 整体分层概览

```mermaid
graph TD
    A[用户态 User Space] -->|系统调用 syscall| B[VFS / Socket / IPC]
    B --> C[进程调度 Scheduler]
    B --> D[内存管理 MM]
    C --> E[体系结构层 arch/]
    D --> E
```

## 2. 核心子系统索引

| 子系统 | 内核目录 | 当前进度 | 关注重点 |
| --- | --- | --- | --- |
| 进程调度 | `kernel/sched/` | 待深入 | CFS、红黑树、调度类 |
| 内存管理 | `mm/` | 待深入 | 页表、伙伴系统、SLUB |
| 虚拟文件系统 | `fs/` | 大纲 | inode、dentry、page cache |
| 网络协议栈 | `net/` | 大纲 | sk_buff、NAPI、epoll |

## 3. 待探索问题清单

- [ ] `task_struct` 中哪些字段决定调度优先级？
- [ ] x86_64 四级页表如何完成虚拟地址到物理地址的转换？
- [ ] 用户态一次 `read()` 如何穿过 VFS 和 page cache？
EOF

git add linux-kernel-architecture.md
git commit -m "init: Linux 内核架构研究大纲" >/dev/null

# Commit 2: expand CFS scheduling + update Mermaid diagram and table
cat > linux-kernel-architecture.md <<'EOF'
# Linux 内核架构研究大纲

> 通过多轮与 AI 对话逐步深入 Linux 内核核心子系统，使用 Git 追踪每次知识增量。

## 1. 整体分层概览

```mermaid
graph TD
    A[用户态 User Space] -->|syscall / trap| B[系统调用入口 entry/]
    B --> C[VFS / Socket / IPC]
    C --> D[进程调度 kernel/sched]
    C --> E[内存管理 mm/]
    D --> F[体系结构层 arch/x86]
    E --> F
    F --> G[硬件层 CPU / MMU / Device]
```

## 2. 核心子系统索引

| 子系统 | 内核目录 | 当前进度 | 关注重点 |
| --- | --- | --- | --- |
| 进程调度 | `kernel/sched/` | 深入中 | CFS `vruntime`、红黑树、`EEVDF` 演进 |
| 内存管理 | `mm/` | 待深入 | 页表、伙伴系统、SLUB |
| 虚拟文件系统 | `fs/` | 大纲 | inode、dentry、page cache |
| 网络协议栈 | `net/` | 大纲 | sk_buff、NAPI、epoll |

## 3. 进程调度（CFS 与调度类）

CFS（Completely Fair Scheduler）核心思想是按权重分配 CPU 时间，用 `vruntime`（虚拟运行时间）衡量任务已获得的公平份额，并将就绪任务组织在以 `vruntime` 为键的红黑树中（最左节点即下一个最应该运行的任务）。

```mermaid
stateDiagram-v2
    [*] --> TASK_RUNNING: fork / wakeup
    TASK_RUNNING --> OnCPU: pick_next_task()
    OnCPU --> TASK_RUNNING: 时间片用尽 / 抢占
    OnCPU --> TASK_INTERRUPTIBLE: 等待事件 (可被信号唤醒)
    OnCPU --> TASK_UNINTERRUPTIBLE: 等待关键 I/O
    TASK_INTERRUPTIBLE --> TASK_RUNNING: wake_up_process()
    TASK_UNINTERRUPTIBLE --> TASK_RUNNING: I/O 完成
    OnCPU --> EXIT_ZOMBIE: do_exit()
    EXIT_ZOMBIE --> [*]: 父进程 wait() 回收
```

### 3.1 调度类优先级链

1. `stop_sched_class`：最高优先级，用于 CPU 热插拔与迁移。
2. `dl_sched_class`：Deadline 实时调度（`SCHED_DEADLINE`）。
3. `rt_sched_class`：传统实时调度（`SCHED_FIFO` / `SCHED_RR`）。
4. `fair_sched_class`：普通任务公平调度（`SCHED_NORMAL` / `SCHED_BATCH`）。
5. `idle_sched_class`：空闲线程 `swapper`。

## 4. 待探索问题清单

- [x] `task_struct` 中哪些字段决定调度优先级？（`prio`、`static_prio`、`se.load.weight`、`se.vruntime`）
- [ ] x86_64 四级页表如何完成虚拟地址到物理地址的转换？
- [ ] 用户态一次 `read()` 如何穿过 VFS 和 page cache？
EOF

git add linux-kernel-architecture.md
git commit -m "docs: 补充进程调度 CFS 细节与状态机 Mermaid 图" >/dev/null

# Commit 3: add virtual memory section + second markdown file
cat > linux-kernel-architecture.md <<'EOF'
# Linux 内核架构研究大纲

> 通过多轮与 AI 对话逐步深入 Linux 内核核心子系统，使用 Git 追踪每次知识增量。

## 1. 整体分层概览

```mermaid
graph TD
    A[用户态 User Space] -->|syscall / trap| B[系统调用入口 entry/]
    B --> C[VFS / Socket / IPC]
    C --> D[进程调度 kernel/sched]
    C --> E[内存管理 mm/]
    D --> F[体系结构层 arch/x86]
    E --> F
    F --> G[硬件层 CPU / MMU / Device]
```

## 2. 核心子系统索引

| 子系统 | 内核目录 | 当前进度 | 关注重点 |
| --- | --- | --- | --- |
| 进程调度 | `kernel/sched/` | 深入中 | CFS `vruntime`、红黑树、`EEVDF` 演进 |
| 内存管理 | `mm/` | 深入中 | 四级页表、TLB、伙伴系统、SLUB、Page Fault |
| 虚拟文件系统 | `fs/` | 大纲 | inode、dentry、page cache |
| 网络协议栈 | `net/` | 大纲 | sk_buff、NAPI、epoll |

## 3. 进程调度（CFS 与调度类）

CFS（Completely Fair Scheduler）核心思想是按权重分配 CPU 时间，用 `vruntime`（虚拟运行时间）衡量任务已获得的公平份额，并将就绪任务组织在以 `vruntime` 为键的红黑树中（最左节点即下一个最应该运行的任务）。

```mermaid
stateDiagram-v2
    [*] --> TASK_RUNNING: fork / wakeup
    TASK_RUNNING --> OnCPU: pick_next_task()
    OnCPU --> TASK_RUNNING: 时间片用尽 / 抢占
    OnCPU --> TASK_INTERRUPTIBLE: 等待事件 (可被信号唤醒)
    OnCPU --> TASK_UNINTERRUPTIBLE: 等待关键 I/O
    TASK_INTERRUPTIBLE --> TASK_RUNNING: wake_up_process()
    TASK_UNINTERRUPTIBLE --> TASK_RUNNING: I/O 完成
    OnCPU --> EXIT_ZOMBIE: do_exit()
    EXIT_ZOMBIE --> [*]: 父进程 wait() 回收
```

### 3.1 调度类优先级链

1. `stop_sched_class`：最高优先级，用于 CPU 热插拔与迁移。
2. `dl_sched_class`：Deadline 实时调度（`SCHED_DEADLINE`）。
3. `rt_sched_class`：传统实时调度（`SCHED_FIFO` / `SCHED_RR`）。
4. `fair_sched_class`：普通任务公平调度（`SCHED_NORMAL` / `SCHED_BATCH`）。
5. `idle_sched_class`：空闲线程 `swapper`。

## 4. 虚拟内存与四级页表（x86_64）

```mermaid
flowchart LR
    VA["虚拟地址 (48-bit)"] --> PGD["PGD (47:39)"]
    PGD --> P4D["P4D (可折叠)"]
    P4D --> PUD["PUD (38:30)"]
    PUD --> PMD["PMD (29:21)"]
    PMD --> PTE["PTE (20:12)"]
    PTE --> PA["物理页帧 PFN + Offset (11:0)"]
```

| 层次 | 索引位宽 | 对应项大小 | 单表覆盖范围 | 备注 |
| --- | --- | --- | --- | --- |
| PGD | 9 bit | 8 B | 256 TB | 页全局目录，基址存于 `CR3` |
| PUD | 9 bit | 8 B | 512 GB | 1 GB 大页可在此层终止 |
| PMD | 9 bit | 8 B | 1 GB | 2 MB 透明大页可在此层终止 |
| PTE | 9 bit | 8 B | 2 MB | 指向 4 KB 物理页帧 |

## 5. 待探索问题清单

- [x] `task_struct` 中哪些字段决定调度优先级？（`prio`、`static_prio`、`se.load.weight`、`se.vruntime`）
- [x] x86_64 四级页表如何完成虚拟地址到物理地址的转换？（`CR3 -> PGD -> PUD -> PMD -> PTE`）
- [ ] 用户态一次 `read()` 如何穿过 VFS 和 page cache？
EOF

cat > mm-subsystem.md <<'EOF'
# 内存管理子系统笔记（`mm/`）

## 核心分配器层次

| 层次 | 分配器 | 管理粒度 | 典型用途 |
| --- | --- | --- | --- |
| 页级 | Buddy System | `2^order` 个 4 KB 页 | 物理页框分配、大块连续内存 |
| 对象级 | SLUB | 固定大小 cache / slab | `task_struct`、`inode`、`dentry` |
| 虚拟连续 | `vmalloc` | 非连续物理页映射 | 内核模块加载、大型驱动缓冲 |

## 缺页异常处理简要流程

```c
// 简化路径（arch/x86/mm/fault.c -> mm/memory.c）
do_user_addr_fault()
  -> find_vma(mm, address)
  -> handle_mm_fault(vma, address, flags, regs)
       -> __handle_mm_fault()
            -> handle_pte_fault()
```
EOF

git add linux-kernel-architecture.md mm-subsystem.md
git commit -m "docs: 补充虚拟内存四级页表与内存子系统表格" >/dev/null

# Optionally leave a realistic unstaged edit so HEAD -> WORKING diff is immediately visible.
if [[ ${WITH_DIRTY} -eq 1 ]]; then
  cat >> linux-kernel-architecture.md <<'EOF'

## 6. 补充：缺页异常与 COW（写时复制）草稿

> 本节为当前工作区未提交草稿，演示「工作区 vs HEAD」的实时对比效果。

`fork()` 创建子进程时不会立刻拷贝父进程所有物理页，而是将双方页表项标记为只读并共享同一物理页；当任一方尝试写入时触发 `#PF` 缺页异常，由 `do_wp_page()` 完成真正的页拷贝与页表更新。
EOF
fi

echo "Demo Git repository created at: ${DEMO_DIR}"
git log --oneline -n 5
