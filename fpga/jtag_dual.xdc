# SPDX-License-Identifier: MIT
# Pin budget for the pin-free host image. Only the audited board pins appear:
# the 50 MHz oscillator and the three LEDs. The JTAG port is a dedicated
# configuration interface (BSCANE2), not package I/O, so it needs no LOC.
#
# The bare-AXI dual top could not become a bitstream because its 32-bit AXI
# slave was a top-level port with no pins (NSTD-1 + UCIO-1). Wrapping it behind
# the USER2 mailbox removes that port entirely; there is no invented pin.
set_property PACKAGE_PIN AA28 [get_ports SYS_CLK]
set_property PACKAGE_PIN P30 [get_ports {led_3bits_tri_o[0]}]
set_property PACKAGE_PIN M30 [get_ports {led_3bits_tri_o[1]}]
set_property PACKAGE_PIN N30 [get_ports {led_3bits_tri_o[2]}]
set_property IOSTANDARD LVCMOS18 [get_ports {SYS_CLK led_3bits_tri_o[*]}]
create_clock -name sys_clk -period 20.000 [get_ports SYS_CLK]
# Require a real hold margin on the board clock. The 2026-12-15 combined image
# met only +0.014 ns and lost the page-15 two-cycle atom ack; the proven
# 645bdca6 placement met +0.052 ns. This strengthens (never weakens) the hold
# requirement so the dont_touch pooling leaf must be placed/routed with margin.
set_clock_uncertainty -hold 0.050 [get_clocks sys_clk]
# LEDs have no external synchronous receiver; all internal paths stay timed.
set_false_path -to [get_ports {led_3bits_tri_o[*]}]
# The mailbox CDC constraints (USER2 TCK clock, held/response payload bounds,
# synchronizer cells) are applied after synthesis by the rendered Tcl, exactly
# as the existing USER2 EW image does.
