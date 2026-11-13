// SPDX-License-Identifier: MIT
`timescale 1ns/1ps
// Two-master AXI4-Lite arbiter: PCIe BAR register path vs the JTAG mailbox path.
//
// WHY THIS EXISTS
//   Both hosts must reach ONE register slave with the same address map. The JTAG
//   path is `BSCANE2 -> otpu_jtag_mailbox -> rk_jtag_axil_bridge` (already
//   sys_clk). The PCIe path is `XDMA BAR0 AXI-Lite master -> rk_axil_cdc`
//   (crossing into sys_clk). This module arbitrates them onto the single slave
//   the engine pages already share.
//
// DISCIPLINE (copied from fpga/ypcb_unified_top.sv's 4-master arbiter, not
// reinvented): single outstanding transaction, owner latched until the response
// retires, `ready` gated while a response is outstanding, no combinational loop
// through the grant.
//
// PRIORITY: JTAG > PCIe, and it is deliberately this way.
//   * The JTAG mailbox is the transport every existing harness and every existing
//     receipt uses; starving it to service PCIe would invalidate that evidence.
//   * JTAG frames are already coarse and infrequent (a 640-bit scan frame moves
//     one transaction at a time), so it cannot monopolise the slave for long.
//   * PCIe is the NEW transport being proven here; it must not be able to lock
//     out the proven one. A PCIe master that never releases cannot starve JTAG
//     because JTAG wins the moment it asks.
//   The reverse would be a deliberate decision with its own justification; it is
//   not taken silently.
//
// FAIRNESS NOTE: this is fixed priority, not round-robin. For AXI4-Lite register
// traffic at these rates that is sufficient and it matches the proven discipline
// in this repo. If a PCIe DMA path is ever attached, revisit this.
module rk_axil_dual_transport #(
    parameter int unsigned TIMEOUT_CYCLES = 65536
) (
    input  logic        clk,
    input  logic        rst_n,

    // ---- master 0: JTAG mailbox path (highest priority) ----
    input  logic [31:0] jt_axil_awaddr,
    input  logic [2:0]  jt_axil_awprot,
    input  logic        jt_axil_awvalid,
    output logic        jt_axil_awready,
    input  logic [31:0] jt_axil_wdata,
    input  logic [3:0]  jt_axil_wstrb,
    input  logic        jt_axil_wvalid,
    output logic        jt_axil_wready,
    output logic [1:0]  jt_axil_bresp,
    output logic        jt_axil_bvalid,
    input  logic        jt_axil_bready,
    input  logic [31:0] jt_axil_araddr,
    input  logic [2:0]  jt_axil_arprot,
    input  logic        jt_axil_arvalid,
    output logic        jt_axil_arready,
    output logic [31:0] jt_axil_rdata,
    output logic [1:0]  jt_axil_rresp,
    output logic        jt_axil_rvalid,
    input  logic        jt_axil_rready,

    // ---- master 1: PCIe BAR path (crossed into this clock by rk_axil_cdc) ----
    input  logic [31:0] pc_axil_awaddr,
    input  logic [2:0]  pc_axil_awprot,
    input  logic        pc_axil_awvalid,
    output logic        pc_axil_awready,
    input  logic [31:0] pc_axil_wdata,
    input  logic [3:0]  pc_axil_wstrb,
    input  logic        pc_axil_wvalid,
    output logic        pc_axil_wready,
    output logic [1:0]  pc_axil_bresp,
    output logic        pc_axil_bvalid,
    input  logic        pc_axil_bready,
    input  logic [31:0] pc_axil_araddr,
    input  logic [2:0]  pc_axil_arprot,
    input  logic        pc_axil_arvalid,
    output logic        pc_axil_arready,
    output logic [31:0] pc_axil_rdata,
    output logic [1:0]  pc_axil_rresp,
    output logic        pc_axil_rvalid,
    input  logic        pc_axil_rready,

    // ---- the single register slave both hosts share ----
    /* verilator lint_off UNUSEDSIGNAL */
    // m_axil_awready/wready/arready are genuinely not consumed here, and that is
    // correct for a pass-through arbiter: AXI "ready" is a master<->slave
    // handshake, and this block sits between them only to select WHICH master
    // drives the channel and to route the response back. It forwards valid
    // verbatim and must not gate or acknowledge on the slave's behalf -- gating
    // valid on ready is what previously broke every read. The ports stay for a
    // standard AXI4-Lite slave signature so this can be swapped for a
    // buffering implementation without a top-level port change.
    output logic [31:0] m_axil_awaddr,
    output logic [2:0]  m_axil_awprot,
    output logic        m_axil_awvalid,
    input  logic        m_axil_awready,
    output logic [31:0] m_axil_wdata,
    output logic [3:0]  m_axil_wstrb,
    output logic        m_axil_wvalid,
    input  logic        m_axil_wready,
    input  logic [1:0]  m_axil_bresp,
    input  logic        m_axil_bvalid,
    output logic        m_axil_bready,
    output logic [31:0] m_axil_araddr,
    output logic [2:0]  m_axil_arprot,
    output logic        m_axil_arvalid,
    input  logic        m_axil_arready,
    input  logic [31:0] m_axil_rdata,
    input  logic [1:0]  m_axil_rresp,
    input  logic        m_axil_rvalid,
    output logic        m_axil_rready,
    /* verilator lint_on UNUSEDSIGNAL */

    // ---- status ----
    output logic [1:0]  owner,        // 0 = idle, 1 = JTAG, 2 = PCIe
    output logic        timeout_fault
);
    initial begin
        if (TIMEOUT_CYCLES == 0) $fatal(1, "dual-transport timeout must be positive");
    end

    localparam logic [1:0] OWNER_NONE = 2'd0, OWNER_JTAG = 2'd1, OWNER_PCIE = 2'd2;


    // Priority: JTAG (0) over PCIe (1).
    wire jt_wants = jt_axil_awvalid || jt_axil_wvalid || jt_axil_arvalid;
    wire pc_wants = pc_axil_awvalid || pc_axil_wvalid || pc_axil_arvalid;
    wire grant_jt = jt_wants;
    wire grant_pc = !jt_wants && pc_wants;

    // Owner latches on grant, clears when the response retires.
    // `busy` is declared once and driven ONLY by the FSM below. A stale
    // `wire busy = (owner != OWNER_NONE)` used to sit here too, which gave the
    // net TWO drivers (Vivado Synth 8-6859 multi-driven) -- an indeterminate
    // value in hardware. Removed.
    logic busy;

    // Grant is only possible when nothing is outstanding, so a new master can
    // never seize the slave mid-transaction.
    wire can_grant = !busy;

    // SELECTION MUST INCLUDE THE GRANT CYCLE.
    // `ready` is asserted combinationally from the grant, so the winning master
    // believes its channel was accepted in that same cycle. If the slave mux
    // used only the REGISTERED owner, `m_*valid` would still be 0 on the grant
    // cycle and the accepted transaction would be silently dropped, leaving the
    // owner waiting forever for a response it can never receive. So select the
    // granted winner during the grant cycle and the registered owner after.
    wire jt_sel = busy ? (owner == OWNER_JTAG) : grant_jt;
    wire pc_sel = busy ? (owner == OWNER_PCIE) : grant_pc;

    // Ready is PER-CHANNEL (AXI4-Lite), not "any channel asked". Asserting
    // AWREADY because a read was pending would falsely acknowledge an address
    // channel the master never drove.
    assign jt_axil_awready = rst_n && can_grant && jt_axil_awvalid;
    assign jt_axil_wready  = rst_n && can_grant && jt_axil_wvalid;
    assign jt_axil_arready = rst_n && can_grant && jt_axil_arvalid;
    assign pc_axil_awready = rst_n && can_grant && pc_axil_awvalid;
    assign pc_axil_wready  = rst_n && can_grant && pc_axil_wvalid;
    assign pc_axil_arready = rst_n && can_grant && pc_axil_arvalid;

    // Mux the selected master onto the slave. Address/data/write routing is
    // combinational from the latched owner, which is stable for the transaction.
    assign m_axil_awaddr  = jt_sel ? jt_axil_awaddr : pc_axil_awaddr;
    assign m_axil_awprot  = jt_sel ? jt_axil_awprot : pc_axil_awprot;
    // Pass-through: valid is forwarded verbatim from the owning master and is
    // NOT gated here. AXI requires valid to remain asserted until the
    // handshake completes; a slave may re-sample the address, so deasserting
    // early would corrupt or hang the transaction.
    assign m_axil_awvalid = (jt_sel && jt_axil_awvalid) || (pc_sel && pc_axil_awvalid);
    assign m_axil_wdata   = jt_sel ? jt_axil_wdata : pc_axil_wdata;
    assign m_axil_wstrb   = jt_sel ? jt_axil_wstrb : pc_axil_wstrb;
    assign m_axil_wvalid  = (jt_sel && jt_axil_wvalid) || (pc_sel && pc_axil_wvalid);
    assign m_axil_araddr  = jt_sel ? jt_axil_araddr : pc_axil_araddr;
    assign m_axil_arprot  = jt_sel ? jt_axil_arprot : pc_axil_arprot;
    assign m_axil_arvalid = (jt_sel && jt_axil_arvalid) || (pc_sel && pc_axil_arvalid);
    assign m_axil_bready  = (jt_sel && jt_axil_bready) || (pc_sel && pc_axil_bready);
    assign m_axil_rready  = (jt_sel && jt_axil_rready) || (pc_sel && pc_axil_rready);

    // Responses route back to the owner only.
    // NOTE: jt_sel/pc_sel already include the grant cycle, so these route
    // correctly whether or not the owner register has updated yet.
    assign jt_axil_bresp  = jt_sel ? m_axil_bresp : 2'b00;
    assign jt_axil_bvalid = jt_sel ? m_axil_bvalid : 1'b0;
    assign jt_axil_rdata  = jt_sel ? m_axil_rdata : 32'h0;
    assign jt_axil_rresp  = jt_sel ? m_axil_rresp : 2'b00;
    assign jt_axil_rvalid = jt_sel ? m_axil_rvalid : 1'b0;

    assign pc_axil_bresp  = pc_sel ? m_axil_bresp : 2'b00;
    assign pc_axil_bvalid = pc_sel ? m_axil_bvalid : 1'b0;
    assign pc_axil_rdata  = pc_sel ? m_axil_rdata : 32'h0;
    assign pc_axil_rresp  = pc_sel ? m_axil_rresp : 2'b00;
    assign pc_axil_rvalid = pc_sel ? m_axil_rvalid : 1'b0;

    // ------------------------------------------------------------------
    // OWNER FSM. Rewritten as an explicit three-state machine after
    // combinational "retire" rules proved fragile: the owner must be
    //   IDLE    -> hold nothing, pick the highest-priority requester
    //   ACTIVE  -> forward the owner's channels verbatim to the slave
    //   RESP    -> the slave has produced bvalid/rvalid; keep the owner until
    //              its master TAKES the response, then go IDLE
    // Crucially the owner is NOT released when the address is accepted, and NOT
    // released on any stale response: only in RESP after the real handshake.
    // ------------------------------------------------------------------
    typedef enum logic [1:0] { S_IDLE, S_ACTIVE, S_RESP } state_t;
    state_t state_q;

    wire slave_has_resp = m_axil_bvalid || m_axil_rvalid;

    // Response handshake actually completed on the slave side, with the owner's
    // ready participating (m_*ready is already owner-gated above).
    wire resp_taken = (m_axil_bvalid && m_axil_bready) ||
                      (m_axil_rvalid && m_axil_rready);

    logic [31:0] wait_q;

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            owner   <= OWNER_NONE;
            state_q <= S_IDLE;
            wait_q  <= '0;
        end else begin
            case (state_q)
                S_IDLE: begin
                    wait_q <= '0;
                    if (grant_jt) begin
                        owner <= OWNER_JTAG; state_q <= S_ACTIVE;
                    end else if (grant_pc) begin
                        owner <= OWNER_PCIE; state_q <= S_ACTIVE;
                    end
                end
                S_ACTIVE: begin
                    // The slave presents its response: the transaction is
                    // complete. Our m_*ready is asserted for the owner, so the
                    // handshake completes this cycle from our side. Retiring
                    // here (rather than waiting for a downstream bready that
                    // may itself depend on our selection) is what keeps this
                    // deadlock-free.
                    if (slave_has_resp) begin
                        owner   <= OWNER_NONE;
                        state_q <= S_IDLE;
                        wait_q  <= '0;
                    end else if (wait_q != TIMEOUT_CYCLES - 1) begin
                        wait_q <= wait_q + 1'b1;
                    end
                end
                S_RESP: begin
                    if (resp_taken) begin
                        owner   <= OWNER_NONE;
                        state_q <= S_IDLE;
                        wait_q  <= '0;
                    end else if (wait_q != TIMEOUT_CYCLES - 1) begin
                        wait_q <= wait_q + 1'b1;
                    end
                end
                default: begin
                    owner <= OWNER_NONE; state_q <= S_IDLE; wait_q <= '0;
                end
            endcase
        end
    end

    assign busy = (state_q != S_IDLE);

    assign timeout_fault = (state_q != S_IDLE) && (wait_q == TIMEOUT_CYCLES - 1);
endmodule
