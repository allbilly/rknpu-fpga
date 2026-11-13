// SPDX-License-Identifier: MIT
`timescale 1ns/1ps
// AXI4-Lite clock-domain crossing: xdma_aclk (PCIe, 125/250 MHz) -> sys_clk (50 MHz).
//
// WHY THIS EXISTS
//   The unified image's host path is xdma-free: BSCANE2 -> otpu_jtag_mailbox ->
//   rk_jtag_axil_bridge, all in the sys_clk domain. Adding PCIe means a SECOND
//   master whose clock (xdma_aclk) is unrelated to sys_clk, so its AXI4-Lite
//   traffic must cross a genuine asynchronous boundary before it can share the
//   one slave. `rk_pcie_jtag_maintenance_frontend` does NOT do this: its own
//   header says "External PCIe/CDC/link-reset integration must preserve this
//   transaction epoch" — i.e. the crossing is external to that module. This
//   module is that crossing, for the AXI-Lite *register* path only.
//
// DESIGN: one outstanding transaction, request/acknowledge handshake
//   An AXI4-Lite transaction is accepted on the source side, its address/data/
//   strobes/write flag are held stable across the crossing, and the destination
//   side asserts `req` once it has observed a stable request. The destination
//   completes, latches the response, and pulses `ack` back through a
//   synchroniser. Only then does the source side raise bvalid/rvalid.
//
//   This deliberately does NOT use a fancy async FIFO: AXI4-Lite has no bursts
//   and this project's whole discipline is "single outstanding transaction,
//   owner latched for the response" (the same rule the 4-master memory arbiter
//   follows). A handshake crossing preserves that rule instead of inventing a
//   new one.
//
// RESET
//   Async-assert / sync-release in EACH domain, so a reset in either domain
//   quiesces that side without needing the other's clock. This is the reset
//   discipline the repo already uses for `rk_startup_reset`.
//
// SCOPE — read this before trusting it
//   * `req_*` fields are held STABLE for the whole transaction; that is what
//     makes the multi-bit crossing safe (they are not treated as independent
//     bits — they are a payload qualified by a single-bit toggle handshake).
//   * Only the AXI-Lite *register* path crosses here. There is no AXI4 burst
//     DMA crossing; the XDMA `M_AXI` DMA master is NOT connected in this image.
//   * No formal proof and no hardware link test backs this yet.
module rk_axil_cdc #(
    // Watchdog: a request that never completes must fault, not hang.
    parameter int unsigned TIMEOUT_CYCLES = 65536
) (
    // ---- source domain (xdma_aclk) ----
    input  logic        src_clk,
    input  logic        src_rst_n,
    input  logic [31:0] s_axil_awaddr,
    input  logic [2:0]  s_axil_awprot,
    input  logic        s_axil_awvalid,
    output logic        s_axil_awready,
    input  logic [31:0] s_axil_wdata,
    input  logic [3:0]  s_axil_wstrb,
    input  logic        s_axil_wvalid,
    output logic        s_axil_wready,
    output logic [1:0]  s_axil_bresp,
    output logic        s_axil_bvalid,
    input  logic        s_axil_bready,
    input  logic [31:0] s_axil_araddr,
    input  logic [2:0]  s_axil_arprot,
    input  logic        s_axil_arvalid,
    output logic        s_axil_arready,
    output logic [31:0] s_axil_rdata,
    output logic [1:0]  s_axil_rresp,
    output logic        s_axil_rvalid,
    input  logic        s_axil_rready,
    // ---- destination domain (sys_clk) ----
    input  logic        dst_clk,
    input  logic        dst_rst_n,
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
    // ---- status ----
    output logic        busy,
    output logic        timeout_fault
);
    // ------------------------------------------------------------------
    // Payload. Held stable while a transaction is in flight; qualified by
    // the single-bit toggle handshake below, so no multi-bit CDC hazard.
    // ------------------------------------------------------------------
    logic [31:0] addr_q;
    logic [2:0]  prot_q;
    logic [31:0] wdata_q;
    logic [3:0]  wstrb_q;
    logic        write_q;      // 1 = write, 0 = read
    logic        src_active_q; // source owns a transaction

    // Request handshake: src flips req_toggle on issue; dst sees the flipped
    // value (2-FF synchronised) and starts the transaction.
    logic src_req_toggle_q;
    logic dst_req_sync1_q, dst_req_toggle_q;

    // Response handshake: dst flips rsp_toggle on completion; src sees it.
    logic dst_rsp_toggle_q;
    logic src_rsp_sync1_q, src_rsp_toggle_q;
    // Last ack toggle the source domain has consumed (local history).
    logic src_rsp_seen_q;

    // Response payload, produced in dst domain, consumed in src domain. Held
    // stable from the ack toggle until the next transaction starts, so it is
    // safe to sample it once the ack synchroniser reports a change.
    logic [31:0] dst_rdata_q;
    logic [1:0]  dst_resp_q;

    // FREE-RUNNING watchdogs, one per domain (no cross-domain counters).
    logic [31:0] src_wait_q, dst_wait_q;

    // ------------------------------------------------------------------
    // Source side: accept one AXI4-Lite transaction, then wait for ack.
    // ------------------------------------------------------------------
    wire src_idle = !src_active_q;

    assign s_axil_awready = src_rst_n && src_idle && !s_axil_bvalid;
    assign s_axil_wready  = src_rst_n && src_idle && !s_axil_bvalid;
    assign s_axil_arready = src_rst_n && src_idle && !s_axil_rvalid;

    // A write is issued when AW and W have both been accepted (AXI4-Lite
    // permits them independently); a read when AR is accepted. The payload
    // registers are loaded at that instant and never change until ack.
    wire src_issue_write = src_rst_n && src_idle && s_axil_awvalid && s_axil_wvalid
                          && !s_axil_arvalid && !s_axil_bvalid;
    wire src_issue_read  = src_rst_n && src_idle && s_axil_arvalid
                          && !s_axil_awvalid && !s_axil_bvalid;

    always_ff @(posedge src_clk or negedge src_rst_n) begin
        if (!src_rst_n) begin
            addr_q <= '0; prot_q <= '0; wdata_q <= '0; wstrb_q <= '0;
            write_q <= 1'b0; src_active_q <= 1'b0;
            src_req_toggle_q <= 1'b0;
            s_axil_bresp <= 2'b00; s_axil_bvalid <= 1'b0;
            s_axil_rdata <= '0; s_axil_rresp <= 2'b00; s_axil_rvalid <= 1'b0;
            src_wait_q <= '0;
            src_rsp_seen_q <= 1'b0;   // single driver: this block only
        end else begin
            // Payload latch on issue.
            if (src_issue_write) begin
                addr_q  <= s_axil_awaddr;
                prot_q  <= s_axil_awprot;
                wdata_q <= s_axil_wdata;
                wstrb_q <= s_axil_wstrb;
                write_q <= 1'b1;
                src_active_q <= 1'b1;
                src_req_toggle_q <= ~src_req_toggle_q;
                src_wait_q <= '0;
            end else if (src_issue_read) begin
                addr_q  <= s_axil_araddr;
                prot_q  <= s_axil_arprot;
                wdata_q <= '0;
                wstrb_q <= '0;
                write_q <= 1'b0;
                src_active_q <= 1'b1;
                src_req_toggle_q <= ~src_req_toggle_q;
                src_wait_q <= '0;
            end

            // Response presented once the SYNCHRONISED ack toggle differs from
            // the value this domain last consumed. Comparing against the raw
            // dst-domain toggle would (a) sample a signal from the other clock
            // and (b) read dst_resp_q/dst_rdata_q before the synchroniser has
            // settled. `src_rsp_seen_q` is the locally-observed history.
            if (src_active_q && (src_rsp_toggle_q != src_rsp_seen_q) &&
                !s_axil_bvalid && !s_axil_rvalid) begin
                src_rsp_seen_q <= src_rsp_toggle_q;
                if (write_q) begin
                    s_axil_bresp  <= dst_resp_q;
                    s_axil_bvalid <= 1'b1;
                end else begin
                    s_axil_rdata  <= dst_rdata_q;
                    s_axil_rresp  <= dst_resp_q;
                    s_axil_rvalid <= 1'b1;
                end
            end

            // Transaction retires when the master takes the response.
            if ((s_axil_bvalid && s_axil_bready) || (s_axil_rvalid && s_axil_rready)) begin
                s_axil_bvalid <= 1'b0;
                s_axil_rvalid <= 1'b0;
                src_active_q  <= 1'b0;
                src_wait_q    <= '0;
            end else if (src_active_q && !s_axil_bvalid && !s_axil_rvalid) begin
                if (src_wait_q == TIMEOUT_CYCLES - 1) src_wait_q <= src_wait_q;  // hold fault
                else src_wait_q <= src_wait_q + 1'b1;
            end
        end
    end

    // Synchronise the destination ack toggle into the source domain (2 FF).
    always_ff @(posedge src_clk or negedge src_rst_n) begin
        if (!src_rst_n) begin
            src_rsp_sync1_q <= 1'b0;
            src_rsp_toggle_q <= 1'b0;
            // NOTE: src_rsp_seen_q is reset in the MAIN source block, not here.
            // Resetting it in this second always_ff too made it a
            // multiple-driver variable (Verilator MULTIDRIVEN), which is
            // undefined behaviour in simulation and synthesis.
        end else begin
            src_rsp_sync1_q  <= dst_rsp_toggle_q;
            src_rsp_toggle_q <= src_rsp_sync1_q;
        end
    end

    assign timeout_fault = (src_wait_q == TIMEOUT_CYCLES - 1) && src_active_q;
    assign busy = src_active_q;

    // ------------------------------------------------------------------
    // Destination side: observe the request toggle, run one transaction,
    // then flip the response toggle.
    // ------------------------------------------------------------------
    assign m_axil_awaddr = addr_q;
    assign m_axil_awprot = prot_q;
    assign m_axil_wdata  = wdata_q;
    assign m_axil_wstrb  = wstrb_q;
    assign m_axil_araddr = addr_q;
    assign m_axil_arprot = prot_q;

    logic dst_active_q;
    // Last request toggle this domain has acted on (local history, not the raw
    // src-domain signal).
    logic dst_req_seen_q;
    // AXI4-Lite requires the address and data channels to be *accepted*
    // (valid && ready) before the transaction is considered issued, and the
    // response can be held. These latch per-channel acceptance so a slave that
    // delays ready is handled correctly instead of having its ready ignored.
    logic dst_aw_done_q, dst_w_done_q, dst_ar_done_q;

    // Exactly one transaction is presented at a time, and only after the
    // request toggle has been observed to change.
    assign m_axil_awvalid = dst_rst_n && dst_active_q && write_q
                            && !dst_aw_done_q;
    assign m_axil_wvalid  = dst_rst_n && dst_active_q && write_q
                            && !dst_w_done_q;
    assign m_axil_arvalid = dst_rst_n && dst_active_q && !write_q
                            && !dst_ar_done_q;
    assign m_axil_bready  = dst_rst_n && dst_active_q && write_q;
    assign m_axil_rready  = dst_rst_n && dst_active_q && !write_q;

    always_ff @(posedge dst_clk or negedge dst_rst_n) begin
        if (!dst_rst_n) begin
            dst_req_sync1_q <= 1'b0; dst_req_toggle_q <= 1'b0;
            dst_rsp_toggle_q <= 1'b0;
            dst_rdata_q <= '0; dst_resp_q <= 2'b00;
            dst_active_q <= 1'b0;
            dst_req_seen_q <= 1'b0;
            dst_aw_done_q <= 1'b0; dst_w_done_q <= 1'b0; dst_ar_done_q <= 1'b0;
            dst_wait_q <= '0;
        end else begin
            // Request synchroniser (2 FF).
            dst_req_sync1_q  <= src_req_toggle_q;
            dst_req_toggle_q <= dst_req_sync1_q;

            // Start a transaction when the SYNCHRONISED request toggle changes
            // from the value this domain last acted on. Comparing against the
            // raw src-domain toggle would sample a signal that belongs to the
            // other clock; `dst_req_seen_q` is the locally-observed history.
            if (!dst_active_q && (dst_req_toggle_q != dst_req_seen_q)) begin
                dst_active_q <= 1'b1;
                dst_req_seen_q <= dst_req_toggle_q;
                dst_aw_done_q <= 1'b0; dst_w_done_q <= 1'b0; dst_ar_done_q <= 1'b0;
                dst_wait_q   <= '0;
            end

            // Record channel acceptance in the issuing cycle and after.
            if (dst_active_q && write_q) begin
                if (m_axil_awvalid && m_axil_awready) dst_aw_done_q <= 1'b1;
                if (m_axil_wvalid  && m_axil_wready)  dst_w_done_q  <= 1'b1;
            end else if (dst_active_q && !write_q) begin
                if (m_axil_arvalid && m_axil_arready) dst_ar_done_q <= 1'b1;
            end

            // Complete on the slave's response.
            if (dst_active_q) begin
                if (write_q && dst_aw_done_q && dst_w_done_q && m_axil_bvalid) begin
                    dst_resp_q <= m_axil_bresp;
                    dst_rdata_q <= '0;
                    dst_rsp_toggle_q <= ~dst_rsp_toggle_q;
                    dst_active_q <= 1'b0;
                end else if (!write_q && dst_ar_done_q && m_axil_rvalid) begin
                    dst_resp_q <= m_axil_rresp;
                    dst_rdata_q <= m_axil_rdata;
                    dst_rsp_toggle_q <= ~dst_rsp_toggle_q;
                    dst_active_q <= 1'b0;
                end else if (dst_wait_q != TIMEOUT_CYCLES - 1) begin
                    dst_wait_q <= dst_wait_q + 1'b1;
                end
            end
        end
    end
endmodule
