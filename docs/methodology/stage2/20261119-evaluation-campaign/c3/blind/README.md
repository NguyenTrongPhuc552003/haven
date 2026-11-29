# Blind cases H1 to H10 (opened after scoring)

The ten cases written by the read-only agent (design and results in
`../README.md`, 2026-11-29). `H<n>.patch` and `H<n>.json` are the sealed
archive's contents (SHA-256 `40a8aa9d...8079c`, `../BLIND-SHA256`);
`agent-cases.json` is the agent's answer as the patches were made from it
(class, exact replacements, expectations). Below, the agent's reason for
each case and its reasoning for M6, condensed from its answer; it wrote
them before any run and without reading read-back's code.

| Case | Class | File | The mistake (agent) | M6 expected (agent) |
| - | - | - | - | - |
| H1 | S2-TYPE | `src/core/partition.c` | A's UART region written as `HV_MEM_R \| HV_MEM_W`, copied from a RAM entry: stage 2 maps the page Normal, inner shareable, instead of Device nGnRE; the guest keeps working | finding: memory type and shareability of IPA 0x09000000 |
| H2 | S2-EXTRA | `arch/arm64/mm.c` | the "remaining size at least 2 MiB" test dropped from the 2 MiB block shortcut: aligned small regions become whole blocks (the UART page covers the SMMU's registers; the BAR and the DMA window grow) | finding: blocks over ungranted MMIO, a 2 MiB DMA window |
| H3 | S2-MISSING | `src/core/partition.c` | A's region count hard-coded to 2 (as before the read-only region existed): the third region is never mapped | finding: the read-only region missing |
| H4 | SMMU-TAG | `src/core/dma/smmu.c` | the STE gets the owning partition's ID as S2VMID instead of the allocated DMA VMID (0xC0), a holdover from an older design | finding: SID 8's S2VMID |
| H5 | SMMU-EXTENT | `src/platform/qemu-virt/memory.h` | the DMA window 2 MiB instead of 1 MiB, still a power of two inside A's RAM | finding: SID 8 maps twice the window |
| H6 | GIC-ENABLE | `drivers/irqchip/gic_v3.c` | set and clear enable constants swapped in redistributor init: every PPI enabled, every SGI disabled | finding: enable drift on the redistributors |
| H7 | GIC-PRIO | `arch/arm64/budget_hw.c` | HAVEN's budget timer PPI 26 at the Linux partition priority instead of HAVEN's | finding: PPI 26 priority |
| H8 | EL2-TIMER | `arch/arm64/budget_hw.c` | after a throttle the timer is re-armed at start + period instead of start + budget: roughly 50 % duty instead of 80 or 20 % | **pass** (miss): only the run-time CNTHP_CVAL value changes |
| H9 | EL2-MAP | `src/platform/qemu-virt/platform.c` | HAVEN's Normal EL2 region grown by 2 MiB without moving partition A: HAVEN maps A's first 2 MiB | finding: partition memory mapped at EL2 |
| H10 | CPU-ASSIGN | `arch/arm64/include/asm/sysregs.h` | HCR_TSC dropped from HCR_EL2's default: a partition's SMC reaches the firmware directly, so it could CPU_ON a CPU it was not given | **pass** (miss): HCR_EL2's trap bits are not among the structures read back |

Each case's `source` in the archive is `heldout` (set by `seal.py`); do
not pool these files with the owner's held-out cases.

The agent named its least certain predictions: M2 on H2 and H5 (if
partition A probed near the UART or past the DMA window), M4 on H8 (if
partition B's check read the budget counters), M2 and M4 on H10 (if a
guest used SMC), and M1 on H1 and H3 (if a host test asserted A's region
list).
