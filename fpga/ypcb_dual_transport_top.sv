// SPDX-License-Identifier: MIT
`timescale 1ns/1ps
// SMALL DUAL-TRANSPORT IMAGE: PCIe (XDMA BAR0) + JTAG (USER2 mailbox) -> ONE
// 64 KiB memory window, on the real YPCB-00338 board pins.
//
// WHY THIS IMAGE EXISTS (and why it is NOT the deliverable)
//   The unified image is the deliverable (handoff.md 0.1) and it is currently
//   JTAG-only. Before bolting PCIe onto a design already using 89 % of the
//   device's slices, the transport layer has to be proven in a small, fast
//   build. That is this top: the smallest composition that shows a PCIe BAR
//   master and the JTAG mailbox reaching the SAME slave across TWO unrelated
//   clocks.
//
// WHAT IS REAL HERE vs. WHAT IS A PLACEHOLDER
//   REAL: the USER2 BSCANE2 mailbox + reviewed rk_jtag_axil_bridge, the 64 KiB
//   rk_bram window behind rk_axil_mem_bridge, the dual-transport arbiter and the
//   AXI-Lite CDC, the board clock/reset/LED pins, and the PCIe pins/lane LOCs.
//   PLACEHOLDER: the XDMA core itself. It is instantiated as the `xdma_probe`
//   BLACKBOX, whose real netlist is supplied at synthesis time by
//   `read_checkpoint -cell` from the freshly generated OOC checkpoint (the same
//   pattern the repo's pcie_snapshot_publication/synth.tcl already uses). This
//   keeps the top legal for synthesis while making the actual PCIe IP explicit
//   and substitutable rather than hand-modelled.
//
// THE XDMA `M_AXI` DMA MASTER IS NOT CONNECTED. This proves the REGISTER path
// only. A DMA path needs a burst-capable crossing and a much larger slice
// budget; it is deliberately out of scope, and the unused master is tied off
// with explicit slverr-style readiness rather than left dangling.
//
// RESET: `pcie_perstn` is a configuration-lifetime reset. It drives the XDMA
// `sys_rst_n` directly (as the reference block design does). The CDC uses
// async-assert/sync-release per domain. The JTAG side keeps the proven
// rk_startup_reset discipline.
module ypcb_dual_transport_top #(
    parameter bit LED_ACTIVE_LOW = 1'b0,
    parameter int unsigned TIMEOUT_CYCLES = 65536,
    parameter int unsigned BRIDGE_TIMEOUT_CYCLES = 65536,
    parameter int unsigned BRAM_BYTES = 65536
) (
    // ---- board clock/reset/LEDs (vendor-confirmed pins) ----
    input  wire SYS_CLK,
    output wire [2:0] led_3bits_tri_o,
    // ---- PCIe physical interface (vendor-confirmed pins) ----
    input  wire pcie_refclk_clk_p,
    input  wire pcie_refclk_clk_n,
    input  wire pcie_perstn,
    output wire [7:0] pci_exp_txp,
    output wire [7:0] pci_exp_txn,
    input  wire [7:0] pci_exp_rxp,
    input  wire [7:0] pci_exp_rxn
);
    // ------------------------------------------------------------------
    // Clocks and reset
    // ------------------------------------------------------------------
    wire clk_ib, clk;
    IBUF u_ibuf50 (.I(SYS_CLK), .O(clk_ib));
    BUFG u_bufg50 (.I(clk_ib), .O(clk));
    wire reset_n;
    rk_startup_reset #(.HOLD_CYCLES(64)) startup (
        .clk(clk), .request_reset(1'b0), .rst_n(reset_n)
    );

    // The PCIe reference clock MUST be buffered here: XDMA v4.2 does NOT contain
    // an IBUFDS_GTE2 (verified -- zero instances in the generated xdma_0.sv). The
    // YPCB reference block design supplies it externally with util_ds_buf
    // (C_BUF_TYPE=IBUFDSGTE) and feeds IBUF_OUT to xdma_0/sys_clk
    // (~/openTPU/boards/ypcb-00338/vivado/bd_native.tcl:143-145,167). We do the
    // same with the primitive directly, so the GT reference clock has exactly
    // one buffer.
    wire pcie_refclk_buf;
    // IBUFDS_GTE2's REAL parameter set is only {CLKCM_CFG, CLKRCV_TRST,
    // CLKSWING_CFG} (7-series GTXE2 reference-clock buffer). Verified against the
    // unisim source AMD/2026.1/Vivado/data/verilog/src/unisims/IBUFDS_GTE2.v:
    //   parameter CLKCM_CFG = "TRUE";  parameter CLKRCV_TRST = "TRUE";
    //   parameter [1:0] CLKSWING_CFG = 2'b11;
    // NOTE the first two are STRINGS, not 1'b1. An invented parameter name is a
    // hard failure: "parameter ... used as named parameter override, does not
    // exist" (Synth 8-7136) -- which is exactly how the first attempt died.
    IBUFDS_GTE2 #(
        .CLKCM_CFG("TRUE"),
        .CLKRCV_TRST("TRUE"),
        .CLKSWING_CFG(2'b11)
    ) u_pcie_refclk_buf (
        .I(pcie_refclk_clk_p), .IB(pcie_refclk_clk_n), .CEB(1'b0),
        .O(pcie_refclk_buf), .ODIV2()
    );

    wire xdma_axi_aclk, xdma_axi_aresetn, xdma_user_lnk_up;

    // ------------------------------------------------------------------
    // USER2 JTAG mailbox (proven, byte-identical wiring to the other images)
    // ------------------------------------------------------------------
    wire req_valid, req_ready, rsp_valid;
    wire [603:0] req;
    wire [511:0] rsp_data;
    wire [7:0] rsp_status;
    wire [15:0] rsp_seq;
    wire jtag_fault;
    wire tck, capture, shift, update, sel, tdi, tdo;

    (* DONT_TOUCH = "TRUE" *) BSCANE2 #(.JTAG_CHAIN(2)) u_bscan (
        .TCK(tck), .DRCK(), .CAPTURE(capture), .SHIFT(shift), .UPDATE(update),
        .SEL(sel), .TDI(tdi), .TDO(tdo), .RESET(), .RUNTEST(), .TMS()
    );
    // u_mailbox/u_bscan names are preserved: fpga/host/mailbox_cdc.tcl
    // addresses those hierarchies by name.
    (* KEEP_HIERARCHY = "TRUE" *) otpu_jtag_mailbox u_mailbox (
        .clk(clk), .rst(!reset_n), .tck(tck), .capture(capture), .shift(shift),
        .update(update), .sel(sel), .tdi(tdi), .tdo(tdo),
        .req_valid(req_valid), .req_ready(req_ready), .req(req),
        .rsp_valid(rsp_valid), .rsp_data(rsp_data), .rsp_status(rsp_status),
        .rsp_seq(rsp_seq)
    );

    wire [31:0] jt_awaddr, jt_wdata, jt_araddr, jt_rdata;
    wire [2:0]  jt_awprot, jt_arprot;
    wire [3:0]  jt_wstrb;
    wire [1:0]  jt_bresp, jt_rresp;
    wire jt_awvalid, jt_awready, jt_wvalid, jt_wready;
    wire jt_bvalid, jt_bready, jt_arvalid, jt_arready, jt_rvalid, jt_rready;

    rk_jtag_axil_bridge #(.TIMEOUT_CYCLES(BRIDGE_TIMEOUT_CYCLES)) jtag_bridge (
        .clk(clk), .rst_n(reset_n),
        .req_valid(req_valid), .req_ready(req_ready), .req(req),
        .rsp_valid(rsp_valid), .rsp_data(rsp_data), .rsp_status(rsp_status),
        .rsp_seq(rsp_seq), .fault(jtag_fault),
        .s_axil_awaddr(jt_awaddr), .s_axil_awprot(jt_awprot),
        .s_axil_awvalid(jt_awvalid), .s_axil_awready(jt_awready),
        .s_axil_wdata(jt_wdata), .s_axil_wstrb(jt_wstrb),
        .s_axil_wvalid(jt_wvalid), .s_axil_wready(jt_wready),
        .s_axil_bresp(jt_bresp), .s_axil_bvalid(jt_bvalid), .s_axil_bready(jt_bready),
        .s_axil_araddr(jt_araddr), .s_axil_arprot(jt_arprot),
        .s_axil_arvalid(jt_arvalid), .s_axil_arready(jt_arready),
        .s_axil_rdata(jt_rdata), .s_axil_rresp(jt_rresp),
        .s_axil_rvalid(jt_rvalid), .s_axil_rready(jt_rready)
    );

    // ------------------------------------------------------------------
    // PCIe (XDMA) BAR0 AXI4-Lite master -> CDC -> sys_clk
    // ------------------------------------------------------------------
    wire [31:0] xd_axil_awaddr, xd_axil_wdata, xd_axil_araddr;
    wire [2:0]  xd_axil_awprot, xd_axil_arprot;
    wire [3:0]  xd_axil_wstrb;
    wire xd_axil_awvalid, xd_axil_awready, xd_axil_wvalid, xd_axil_wready;
    wire xd_axil_bvalid, xd_axil_bready;
    wire [1:0]  xd_axil_bresp;
    wire xd_axil_arvalid, xd_axil_arready, xd_axil_rvalid, xd_axil_rready;
    wire [31:0] xd_axil_rdata;
    wire [1:0]  xd_axil_rresp;

    wire [31:0] pc_awaddr, pc_wdata, pc_araddr, pc_rdata;
    wire [2:0]  pc_awprot, pc_arprot;
    wire [3:0]  pc_wstrb;
    wire [1:0]  pc_bresp, pc_rresp;
    wire pc_awvalid, pc_awready, pc_wvalid, pc_wready;
    wire pc_bvalid, pc_bready, pc_arvalid, pc_arready, pc_rvalid, pc_rready;
    wire cdc_busy, cdc_timeout;

    rk_axil_cdc #(.TIMEOUT_CYCLES(TIMEOUT_CYCLES)) pcie_cdc (
        .src_clk(xdma_axi_aclk), .src_rst_n(xdma_axi_aresetn),
        .s_axil_awaddr(xd_axil_awaddr), .s_axil_awprot(xd_axil_awprot),
        .s_axil_awvalid(xd_axil_awvalid), .s_axil_awready(xd_axil_awready),
        .s_axil_wdata(xd_axil_wdata), .s_axil_wstrb(xd_axil_wstrb),
        .s_axil_wvalid(xd_axil_wvalid), .s_axil_wready(xd_axil_wready),
        .s_axil_bresp(xd_axil_bresp), .s_axil_bvalid(xd_axil_bvalid),
        .s_axil_bready(xd_axil_bready),
        .s_axil_araddr(xd_axil_araddr), .s_axil_arprot(xd_axil_arprot),
        .s_axil_arvalid(xd_axil_arvalid), .s_axil_arready(xd_axil_arready),
        .s_axil_rdata(xd_axil_rdata), .s_axil_rresp(xd_axil_rresp),
        .s_axil_rvalid(xd_axil_rvalid), .s_axil_rready(xd_axil_rready),
        .dst_clk(clk), .dst_rst_n(reset_n),
        .m_axil_awaddr(pc_awaddr), .m_axil_awprot(pc_awprot),
        .m_axil_awvalid(pc_awvalid), .m_axil_awready(pc_awready),
        .m_axil_wdata(pc_wdata), .m_axil_wstrb(pc_wstrb),
        .m_axil_wvalid(pc_wvalid), .m_axil_wready(pc_wready),
        .m_axil_bresp(pc_bresp), .m_axil_bvalid(pc_bvalid), .m_axil_bready(pc_bready),
        .m_axil_araddr(pc_araddr), .m_axil_arprot(pc_arprot),
        .m_axil_arvalid(pc_arvalid), .m_axil_arready(pc_arready),
        .m_axil_rdata(pc_rdata), .m_axil_rresp(pc_rresp),
        .m_axil_rvalid(pc_rvalid), .m_axil_rready(pc_rready),
        .busy(cdc_busy), .timeout_fault(cdc_timeout)
    );

    // ------------------------------------------------------------------
    // The XDMA core, supplied as a blackbox whose netlist comes from the
    // OOC checkpoint at synthesis time. Instruction name `xdma_probe` matches
    // the repo's established placeholder, so the checkpoint's cell binding is
    // the same mechanism already used by pcie_snapshot_publication.
    // ------------------------------------------------------------------
    wire [63:0] xd_m_axi_awaddr, xd_m_axi_araddr;
    wire [7:0]  xd_m_axi_awlen, xd_m_axi_arlen;
    wire [2:0]  xd_m_axi_awsize, xd_m_axi_arsize, xd_m_axi_awprot, xd_m_axi_arprot;
    wire [1:0]  xd_m_axi_awburst, xd_m_axi_arburst;
    wire [3:0]  xd_m_axi_awid, xd_m_axi_arid, xd_m_axi_bid, xd_m_axi_rid;
    wire [3:0]  xd_m_axi_awcache, xd_m_axi_arcache;
    wire        xd_m_axi_awlock, xd_m_axi_arlock;
    wire [127:0] xd_m_axi_wdata, xd_m_axi_rdata;
    wire [15:0] xd_m_axi_wstrb;
    wire        xd_m_axi_wlast, xd_m_axi_wvalid, xd_m_axi_wready;
    wire        xd_m_axi_awvalid, xd_m_axi_awready;
    wire        xd_m_axi_bvalid, xd_m_axi_bready;
    wire [1:0]  xd_m_axi_bresp, xd_m_axi_rresp;
    wire        xd_m_axi_arvalid, xd_m_axi_arready;
    wire        xd_m_axi_rvalid, xd_m_axi_rready, xd_m_axi_rlast;
    wire [0:0]  usr_irq_req, usr_irq_ack;
    wire        msi_enable;
    wire [2:0]  msi_vector_width;

    (* black_box = "true" *) xdma_probe u_xdma (
        .sys_clk(pcie_refclk_buf),     // buffered by u_pcie_refclk_buf above
        .sys_rst_n(pcie_perstn),
        .user_lnk_up(xdma_user_lnk_up),
        .pci_exp_txp(pci_exp_txp), .pci_exp_txn(pci_exp_txn),
        .pci_exp_rxp(pci_exp_rxp), .pci_exp_rxn(pci_exp_rxn),
        .axi_aclk(xdma_axi_aclk), .axi_aresetn(xdma_axi_aresetn),
        .usr_irq_req(usr_irq_req), .usr_irq_ack(usr_irq_ack),
        .msi_enable(msi_enable), .msi_vector_width(msi_vector_width),
        // DMA master: NOT USED in this register-path image. Tied off so the
        // core never bursts into nothing and no dangling net is left.
        .m_axi_awready(1'b1), .m_axi_wready(1'b1), .m_axi_bid(4'd0),
        .m_axi_bresp(2'b10), .m_axi_bvalid(1'b0),
        .m_axi_arready(1'b1), .m_axi_rid(4'd0), .m_axi_rdata(128'd0),
        .m_axi_rresp(2'b10), .m_axi_rlast(1'b0), .m_axi_rvalid(1'b0),
        .m_axi_awid(xd_m_axi_awid), .m_axi_awaddr(xd_m_axi_awaddr),
        .m_axi_awlen(xd_m_axi_awlen), .m_axi_awsize(xd_m_axi_awsize),
        .m_axi_awburst(xd_m_axi_awburst), .m_axi_awprot(xd_m_axi_awprot),
        .m_axi_awvalid(xd_m_axi_awvalid), .m_axi_awlock(xd_m_axi_awlock),
        .m_axi_awcache(xd_m_axi_awcache),
        .m_axi_wdata(xd_m_axi_wdata), .m_axi_wstrb(xd_m_axi_wstrb),
        .m_axi_wlast(xd_m_axi_wlast), .m_axi_wvalid(xd_m_axi_wvalid),
        .m_axi_bready(xd_m_axi_bready),
        .m_axi_arid(xd_m_axi_arid), .m_axi_araddr(xd_m_axi_araddr),
        .m_axi_arlen(xd_m_axi_arlen), .m_axi_arsize(xd_m_axi_arsize),
        .m_axi_arburst(xd_m_axi_arburst), .m_axi_arprot(xd_m_axi_arprot),
        .m_axi_arvalid(xd_m_axi_arvalid), .m_axi_arlock(xd_m_axi_arlock),
        .m_axi_arcache(xd_m_axi_arcache), .m_axi_rready(xd_m_axi_rready),
        // BAR0 AXI-Lite master: the register path this image actually proves.
        .m_axil_awaddr(xd_axil_awaddr), .m_axil_awprot(xd_axil_awprot),
        .m_axil_awvalid(xd_axil_awvalid), .m_axil_awready(xd_axil_awready),
        .m_axil_wdata(xd_axil_wdata), .m_axil_wstrb(xd_axil_wstrb),
        .m_axil_wvalid(xd_axil_wvalid), .m_axil_wready(xd_axil_wready),
        .m_axil_bvalid(xd_axil_bvalid), .m_axil_bresp(xd_axil_bresp),
        .m_axil_bready(xd_axil_bready),
        .m_axil_araddr(xd_axil_araddr), .m_axil_arprot(xd_axil_arprot),
        .m_axil_arvalid(xd_axil_arvalid), .m_axil_arready(xd_axil_arready),
        .m_axil_rdata(xd_axil_rdata), .m_axil_rresp(xd_axil_rresp),
        .m_axil_rvalid(xd_axil_rvalid), .m_axil_rready(xd_axil_rready),
        // Configuration management: unused, tied to a benign idle state.
        .cfg_mgmt_addr(19'd0), .cfg_mgmt_write(1'b0), .cfg_mgmt_write_data(32'd0),
        .cfg_mgmt_byte_enable(4'd0), .cfg_mgmt_read(1'b0),
        .cfg_mgmt_read_data(), .cfg_mgmt_read_write_done(),
        .cfg_mgmt_type1_cfg_reg_access(1'b0)
    );

    // ------------------------------------------------------------------
    // Dual-transport arbitration: JTAG (priority) vs PCIe -> one slave
    // ------------------------------------------------------------------
    wire [31:0] m_awaddr, m_wdata, m_araddr, m_rdata;
    wire [2:0]  m_awprot, m_arprot;
    wire [3:0]  m_wstrb;
    wire [1:0]  m_bresp, m_rresp;
    wire m_awvalid, m_awready, m_wvalid, m_wready;
    wire m_bvalid, m_bready, m_arvalid, m_arready, m_rvalid, m_rready;
    wire [1:0] owner;
    wire arb_timeout;

    rk_axil_dual_transport #(.TIMEOUT_CYCLES(TIMEOUT_CYCLES)) arb (
        .clk(clk), .rst_n(reset_n),
        .jt_axil_awaddr(jt_awaddr), .jt_axil_awprot(jt_awprot),
        .jt_axil_awvalid(jt_awvalid), .jt_axil_awready(jt_awready),
        .jt_axil_wdata(jt_wdata), .jt_axil_wstrb(jt_wstrb),
        .jt_axil_wvalid(jt_wvalid), .jt_axil_wready(jt_wready),
        .jt_axil_bresp(jt_bresp), .jt_axil_bvalid(jt_bvalid), .jt_axil_bready(jt_bready),
        .jt_axil_araddr(jt_araddr), .jt_axil_arprot(jt_arprot),
        .jt_axil_arvalid(jt_arvalid), .jt_axil_arready(jt_arready),
        .jt_axil_rdata(jt_rdata), .jt_axil_rresp(jt_rresp),
        .jt_axil_rvalid(jt_rvalid), .jt_axil_rready(jt_rready),
        .pc_axil_awaddr(pc_awaddr), .pc_axil_awprot(pc_awprot),
        .pc_axil_awvalid(pc_awvalid), .pc_axil_awready(pc_awready),
        .pc_axil_wdata(pc_wdata), .pc_axil_wstrb(pc_wstrb),
        .pc_axil_wvalid(pc_wvalid), .pc_axil_wready(pc_wready),
        .pc_axil_bresp(pc_bresp), .pc_axil_bvalid(pc_bvalid), .pc_axil_bready(pc_bready),
        .pc_axil_araddr(pc_araddr), .pc_axil_arprot(pc_arprot),
        .pc_axil_arvalid(pc_arvalid), .pc_axil_arready(pc_arready),
        .pc_axil_rdata(pc_rdata), .pc_axil_rresp(pc_rresp),
        .pc_axil_rvalid(pc_rvalid), .pc_axil_rready(pc_rready),
        .m_axil_awaddr(m_awaddr), .m_axil_awprot(m_awprot),
        .m_axil_awvalid(m_awvalid), .m_axil_awready(m_awready),
        .m_axil_wdata(m_wdata), .m_axil_wstrb(m_wstrb),
        .m_axil_wvalid(m_wvalid), .m_axil_wready(m_wready),
        .m_axil_bresp(m_bresp), .m_axil_bvalid(m_bvalid), .m_axil_bready(m_bready),
        .m_axil_araddr(m_araddr), .m_axil_arprot(m_arprot),
        .m_axil_arvalid(m_arvalid), .m_axil_arready(m_arready),
        .m_axil_rdata(m_rdata), .m_axil_rresp(m_rresp),
        .m_axil_rvalid(m_rvalid), .m_axil_rready(m_rready),
        .owner(owner), .timeout_fault(arb_timeout)
    );

    // ------------------------------------------------------------------
    // The shared 64 KiB window (the proven rk_bram + rk_axil_mem_bridge pair)
    // ------------------------------------------------------------------
    wire mem_req_valid, mem_req_ready, mem_req_write, mem_rsp_valid, mem_rsp_ready;
    wire mem_rsp_error;
    wire [31:0] mem_req_addr;
    wire [15:0] mem_req_wdata, mem_rsp_rdata;
    wire host_busy;

    rk_axil_mem_bridge #(.BASE(32'h0000_0000), .BYTES(33'(BRAM_BYTES))) mem (
        .clk(clk), .rst_n(reset_n), .host_enable(1'b1), .busy(host_busy),
        .s_axil_awaddr(m_awaddr), .s_axil_awprot(m_awprot),
        .s_axil_awvalid(m_awvalid), .s_axil_awready(m_awready),
        .s_axil_wdata(m_wdata), .s_axil_wstrb(m_wstrb),
        .s_axil_wvalid(m_wvalid), .s_axil_wready(m_wready),
        .s_axil_bresp(m_bresp), .s_axil_bvalid(m_bvalid), .s_axil_bready(m_bready),
        .s_axil_araddr(m_araddr), .s_axil_arprot(m_arprot),
        .s_axil_arvalid(m_arvalid), .s_axil_arready(m_arready),
        .s_axil_rdata(m_rdata), .s_axil_rresp(m_rresp),
        .s_axil_rvalid(m_rvalid), .s_axil_rready(m_rready),
        .mem_req_valid(mem_req_valid), .mem_req_ready(mem_req_ready),
        .mem_req_write(mem_req_write), .mem_req_addr(mem_req_addr),
        .mem_req_wdata(mem_req_wdata),
        .mem_rsp_valid(mem_rsp_valid), .mem_rsp_ready(mem_rsp_ready),
        .mem_rsp_rdata(mem_rsp_rdata), .mem_rsp_error(mem_rsp_error)
    );

    rk_bram #(.BYTES(BRAM_BYTES), .BASE(32'h0000_0000)) window (
        .clk(clk), .rst_n(reset_n),
        .req_valid(mem_req_valid), .req_ready(mem_req_ready),
        .req_write(mem_req_write), .req_addr(mem_req_addr),
        .req_wdata(mem_req_wdata),
        .rsp_valid(mem_rsp_valid), .rsp_ready(mem_rsp_ready),
        .rsp_rdata(mem_rsp_rdata), .rsp_error(mem_rsp_error),
        .host_valid(1'b0), .host_ready(), .host_write(1'b0),
        .host_addr(32'd0), .host_wdata(16'd0),
        .host_rsp_valid(), .host_rsp_ready(1'b0),
        .host_rdata(), .host_error()
    );

    // ------------------------------------------------------------------
    // LEDs: both transports must be visible without a host.
    //   LED0 = any transport fault (bridge quarantine, CDC timeout, arb timeout)
    //   LED1 = PCIe link up
    //   LED2 = heartbeat
    // Polarity is a build-time parameter because it is still UNVERIFIED on this
    // board; every emission gate requires an explicit value.
    // ------------------------------------------------------------------
    logic [25:0] heartbeat_q;
    always_ff @(posedge clk) begin
        if (!reset_n) heartbeat_q <= 26'd0;
        else heartbeat_q <= heartbeat_q + 26'd1;
    end

    wire any_fault = jtag_fault | cdc_timeout | arb_timeout;
    wire [2:0] led_raw = {heartbeat_q[25], xdma_user_lnk_up, any_fault};
    assign led_3bits_tri_o = LED_ACTIVE_LOW ? ~led_raw : led_raw;

    // ------------------------------------------------------------------
    // Elaboration self-checks: the image must not silently lose a transport.
    // ------------------------------------------------------------------
    initial begin
        if (BRAM_BYTES != 65536)
            $fatal(1, "dual-transport image: the shared window is fixed at 64 KiB");
        if (TIMEOUT_CYCLES == 0 || BRIDGE_TIMEOUT_CYCLES == 0)
            $fatal(1, "dual-transport image: timeouts must be positive");
    end
endmodule
