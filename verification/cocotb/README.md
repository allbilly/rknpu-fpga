# Uniform cocotb harness

One Python-driven harness for the local compute leaves, following the ANE
reference `sim/Makefile` pattern: a per-top source list, a shared utility
module and one oracle-backed test module per family.

```sh
python3 -m venv .venv-cocotb
.venv-cocotb/bin/pip install -r verification/cocotb/requirements.txt
PATH="$PWD/.venv-cocotb/bin:$PATH" make -C verification/cocotb test
```

`SIM=icarus` selects Icarus instead of Verilator. The existing SystemVerilog
benches remain authoritative for the system-level families; this harness is
the uniform path for leaf numerics and is registered in the qualification
manifest as the `cocotb-harness` flow.

The same tests replay the raw-bit differential corpus when it is requested:

```sh
make qualification-differential
RK_DIFF_CORPUS="$PWD/build/differential/corpus.json" \
RK_DIFF_RESULTS_DIR="$PWD/build/differential/results" \
  make cocotb-test
python3 tools/qualification/differential.py collect \
  build/differential/corpus.json build/differential/results \
  build/differential/results.json --target-name cocotb/verilator
python3 tools/qualification/differential.py compare \
  build/differential/corpus.json build/differential/results.json
```

A hardware replay uses the same corpus and `collect --kind hardware
--target-name 'YPCB_00338_1P1 / xc7k480tffg1156-2' --bitstream-sha256 ...`;
`compare` refuses the hardware label without those fields.
