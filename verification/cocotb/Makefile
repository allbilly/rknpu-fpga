# Uniform cocotb harness: one Makefile, one source list per top, one Python
# test module per family. Modelled on the ANE reference sim/Makefile.
SIM ?= verilator
TOPLEVEL_LANG = verilog

TOP ?= rk_fp16_alu
TEST ?= test_ew_fp16_alu
PPU_METHOD ?= 0

ROOT := $(abspath $(dir $(lastword $(MAKEFILE_LIST)))/../..)
RTL := $(ROOT)/rtl

SRCS_rk_fp16_alu          := $(RTL)/rk_fp16_alu.sv
SRCS_rk_fp16_product      := $(RTL)/rk_fp16_product.sv
SRCS_rk_ppu_pool_int_k2s2 := $(RTL)/ppu/rk_ppu_pool_int_k2s2.sv

VERILOG_SOURCES ?= $(SRCS_$(TOP))
ifeq ($(strip $(VERILOG_SOURCES)),)
$(error No VERILOG_SOURCES defined for TOP=$(TOP). Add SRCS_$(TOP) to verification/cocotb/Makefile)
endif

COCOTB_TOPLEVEL     = $(TOP)
COCOTB_TEST_MODULES = $(TEST)
SIM_BUILD           = $(ROOT)/build/cocotb/$(SIM)/$(TOP)/m$(PPU_METHOD)

# The integer reducer's METHOD parameter is the only per-run RTL parameter.
ifeq ($(TOP),rk_ppu_pool_int_k2s2)
  ifeq ($(SIM),verilator)
    COMPILE_ARGS += -GMETHOD=$(PPU_METHOD)
  else
    COMPILE_ARGS += -Prk_ppu_pool_int_k2s2.METHOD=$(PPU_METHOD)
  endif
  export RK_PPU_METHOD := $(PPU_METHOD)
endif

# The tests import the shared `model` oracles and `harness` from this directory.
export PYTHONPATH := $(ROOT):$(CURDIR):$(PYTHONPATH)

include $(shell cocotb-config --makefiles)/Makefile.sim

.PHONY: test test-ew test-cmac test-ppu test-ppu-min

test: test-ew test-cmac test-ppu test-ppu-min

test-ew:
	$(MAKE) TOP=rk_fp16_alu TEST=test_ew_fp16_alu

test-cmac:
	$(MAKE) TOP=rk_fp16_product TEST=test_cmac_product

test-ppu:
	$(MAKE) TOP=rk_ppu_pool_int_k2s2 TEST=test_ppu_pool_int

test-ppu-min:
	$(MAKE) TOP=rk_ppu_pool_int_k2s2 TEST=test_ppu_pool_int PPU_METHOD=1
