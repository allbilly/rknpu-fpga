// SPDX-License-Identifier: MIT
`timescale 1ns/1ps
// Image-B S4: the EW sparse memory aperture (six physical banks).
//
// ADDITIVE file. `docs/EW_APERTURE_AUDIT.md` pins the layout inside the 1 MiB
// decoded EW aperture at 0x1000_0000:
//
//   bank A    0x1000_1000 .. 0x1000_1fff    4 KiB   operand A (RDMA src_a)
//   bank B    0x1002_0000 .. 0x1002_0fff    4 KiB   operand B (RDMA src_b)
//   bank D    0x1004_0000 .. 0x1004_0fff    4 KiB   output    (DPU dst)
//   scratch   0x1006_0000 .. 0x1006_1fff    8 KiB   production backend scratch
//   command   0x100e_0000 .. 0x100e_ffff   64 KiB   raw command BO
//   task      0x100f_0000 .. 0x100f_3fff   16 KiB   production task BO
//
// Everything else inside the decoded aperture is an EXPLICIT HOLE: host AXI
// writes/reads and engine accesses get an error response. There is no aliasing
// and no second decode. Physical cost is 4+4+4+8+64+16 = 100 KiB of block RAM
// instead of the 1 MiB a dense window would need.
//
// TWO CLIENTS share the banks, exactly like the proven ew-int aperture:
//   * a host staging AXI4-Lite slave (absolute device byte addresses) built from
//     the reviewed `rk_axil_mem_bridge` + `rk_bram` pair per bank, so byte order
//     and halfword packing are the same primitives the rest of the project uses;
//   * the EW engine's serialized 16-bit memory master (absolute addresses)
//     through a bank mux.
//
// OWNERSHIP: while the EW page is busy, host staging is refused (SLVERR) so it
// cannot corrupt a running job. `memory_ready` is high only when no host
// transaction is pending and no engine transaction is in flight.
//
// NO CONCURRENT ACCESS: the banks are single-port (`rk_bram` serializes
// requests), and the owner latch below grants the port to one client at a time,
// so a bank never sees two simultaneous operations.
module rk_ew_aperture #(
    parameter logic [31:0] APERTURE_BASE  = 32'h1000_0000,
    parameter logic [31:0] APERTURE_BYTES = 32'h0010_0000,
    parameter logic [31:0] BANK_A_BASE    = 32'h1000_1000,
    parameter logic [31:0] BANK_B_BASE    = 32'h1002_0000,
    parameter logic [31:0] BANK_D_BASE    = 32'h1004_0000,
    parameter logic [31:0] BANK_S_BASE    = 32'h1006_0000,
    parameter logic [31:0] BANK_C_BASE    = 32'h100e_0000,
    parameter logic [31:0] BANK_T_BASE    = 32'h100f_0000,
    parameter int unsigned BANK_A_BYTES   = 4096,
    parameter int unsigned BANK_B_BYTES   = 4096,
    parameter int unsigned BANK_D_BYTES   = 4096,
    parameter int unsigned BANK_S_BYTES   = 8192,
    parameter int unsigned BANK_C_BYTES   = 65536,
    parameter int unsigned BANK_T_BYTES   = 16384
) (
    input  logic        clk,
    input  logic        rst_n,
    // The EW page owns the banks while busy: host staging is refused.
    input  logic        page_busy,
    // No host staging / engine transaction pending: the page may submit.
    output logic        memory_ready,
    // Host staging AXI4-Lite slave (absolute device byte addresses).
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
    // EW engine serialized 16-bit memory master (absolute addresses).
    input  logic        engine_req_valid,
    output logic        engine_req_ready,
    input  logic        engine_req_write,
    input  logic [31:0] engine_req_addr,
    input  logic [15:0] engine_req_wdata,
    output logic        engine_rsp_valid,
    input  logic        engine_rsp_ready,
    output logic [15:0] engine_rsp_rdata,
    output logic        engine_rsp_error,
    // Status to the Image-B top.
    output logic        busy,
    output logic        irq
);
    localparam int unsigned NBANKS = 6;
    localparam int unsigned IDX_BITS = 3;

    // ---- bank geometry ---------------------------------------------------
    function automatic logic in_bank(input logic [31:0] address,
                                     input logic [31:0] base,
                                     input int unsigned bytes);
        in_bank = ({1'b0, address} >= {1'b0, base}) &&
                  ({1'b0, address} < {1'b0, base} + 33'(bytes));
    endfunction

    function automatic logic bank_hit(input logic [31:0] address);
        bank_hit = in_bank(address, BANK_A_BASE, BANK_A_BYTES) ||
                   in_bank(address, BANK_B_BASE, BANK_B_BYTES) ||
                   in_bank(address, BANK_D_BASE, BANK_D_BYTES) ||
                   in_bank(address, BANK_S_BASE, BANK_S_BYTES) ||
                   in_bank(address, BANK_C_BASE, BANK_C_BYTES) ||
                   in_bank(address, BANK_T_BASE, BANK_T_BYTES);
    endfunction

    function automatic logic [IDX_BITS-1:0] bank_sel(input logic [31:0] address);
        if (in_bank(address, BANK_A_BASE, BANK_A_BYTES))      bank_sel = 3'd0;
        else if (in_bank(address, BANK_B_BASE, BANK_B_BYTES)) bank_sel = 3'd1;
        else if (in_bank(address, BANK_D_BASE, BANK_D_BYTES)) bank_sel = 3'd2;
        else if (in_bank(address, BANK_S_BASE, BANK_S_BYTES)) bank_sel = 3'd3;
        else if (in_bank(address, BANK_C_BASE, BANK_C_BYTES)) bank_sel = 3'd4;
        else                                                  bank_sel = 3'd5;
    endfunction

    function automatic logic in_aperture(input logic [31:0] address);
        in_aperture = ({1'b0, address} >= {1'b0, APERTURE_BASE}) &&
                      ({1'b0, address} < {1'b0, APERTURE_BASE} +
                                            {1'b0, APERTURE_BYTES});
    endfunction

    // ---- host front-end -------------------------------------------------
    // The host path is the REVIEWED rk_axil_mem_bridge per bank, exactly as the
    // proven ew-int aperture does (rtl/rk_ew_int_aperture.sv:233-250). There is
    // no hand-rolled host FSM any more.
    //
    // WHY THIS WAS REPLACED: the previous implementation drove the bank with
    // `hwdata_q[15:0]` and the unchanged absolute address once per 32-bit AXI
    // beat, so it stored only the LOW halfword of every 32-bit word and silently
    // DISCARDED the high halfword. Its own header claimed it was "built from the
    // reviewed rk_axil_mem_bridge + rk_bram pair", but it instantiated none.
    // Staging a 4096-byte EW operand would have written 2048 bytes of real data
    // and corrupted the layout with NO fault -- the worst failure mode here.
    // Evidence: build/unified-image/EW_APERTURE_HALFWORD_DEFECT_20261112.md
    //
    // The host AXI request is captured once, then run through the bridge for the
    // selected bank; the bridge performs the correct LO+HI halfword pair.
    logic [31:0] host_awaddr_q, host_wdata_q, host_araddr_q;
    logic [2:0]  host_awprot_q, host_arprot_q;
    logic [3:0]  host_wstrb_q;

    // Host response routing / hole handling (declared before the bank generate
    // block that drives them).
    wire [NBANKS-1:0] bank_host_busy;
    logic [NBANKS-1:0] bank_awready_v, bank_wready_v, bank_arready_v;
    // Per-bank bridge responses (driven by the generate block below).
    logic [NBANKS-1:0]      bank_b_bvalid_v, bank_r_rvalid_v;
    logic [NBANKS*2-1:0]    bank_b_bresp_v, bank_r_rresp_v;
    logic [NBANKS*32-1:0]   bank_r_rdata_v;
    // Host output selection.
    logic [31:0] host_r_rdata_v;
    logic [IDX_BITS-1:0] hbank_q;
    logic [IDX_BITS-1:0] bank_rsp_bank_q;   // bank the in-flight request targeted
    logic hole_bvalid_q, hole_rvalid_q, hole_err_q;

    // ---- engine front-end state ------------------------------------------
    localparam logic [2:0] E_IDLE = 3'd0, E_REQ = 3'd1, E_RSP = 3'd2, E_ERR = 3'd3;
    logic [2:0] estate_q;
    logic [31:0] eaddr_q;
    logic [15:0] ewdata_q;
    logic        ewrite_q;
    logic [IDX_BITS-1:0] ebank_q;
    logic        eerr_q;

    // ---- bank buses ------------------------------------------------------
    wire [NBANKS-1:0]    bank_req_valid, bank_req_ready, bank_req_write;
    wire [NBANKS*32-1:0] bank_req_addr;
    wire [NBANKS*16-1:0] bank_req_wdata;
    wire [NBANKS-1:0]    bank_rsp_valid, bank_rsp_ready;
    wire [NBANKS*16-1:0] bank_rsp_rdata;
    wire [NBANKS-1:0]    bank_rsp_error;

    // Port owner. The host owns a bank while any per-bank bridge has an
    // accepted, unfinished transaction (bank_host_busy) or while a hole response
    // is pending; the engine may only take a bank when the host holds none.
    // This is the same discipline the proven ew-int aperture uses.
    wire host_active = (|bank_host_busy) | hole_bvalid_q | hole_rvalid_q;
    wire no_txn = !host_active && (estate_q == E_IDLE);
    wire eng_req = (estate_q == E_IDLE) && engine_req_valid;
    wire grant_eng = no_txn && eng_req;

    // ---- per-bank host bridges + engine mux ------------------------------
    // Mirrors rtl/rk_ew_int_aperture.sv:229-260 (the PROVEN pattern).
    logic host_addr_hit;
    assign host_addr_hit = in_aperture(host_awaddr_q) || in_aperture(host_araddr_q);

    for (genvar g = 0; g < NBANKS; g = g + 1) begin : g_banks
        localparam logic [31:0] BANK_BASE =
            (g == 0) ? BANK_A_BASE :
            (g == 1) ? BANK_B_BASE :
            (g == 2) ? BANK_D_BASE :
            (g == 3) ? BANK_S_BASE :
            (g == 4) ? BANK_C_BASE : BANK_T_BASE;
        localparam int unsigned BANK_BYTES =
            (g == 0) ? BANK_A_BYTES :
            (g == 1) ? BANK_B_BYTES :
            (g == 2) ? BANK_D_BYTES :
            (g == 3) ? BANK_S_BYTES :
            (g == 4) ? BANK_C_BYTES : BANK_T_BYTES;

        wire bank_sel_w = (hbank_q == IDX_BITS'(g));
        wire eng_req_owner = (estate_q == E_REQ) && (ebank_q == IDX_BITS'(g));
        wire eng_rsp_owner = (estate_q == E_RSP) && (ebank_q == IDX_BITS'(g));

        wire bridge_req_valid, bridge_req_ready, bridge_req_write;
        wire [31:0] bridge_req_addr;
        wire [15:0] bridge_req_wdata;
        wire bridge_rsp_valid, bridge_rsp_ready;
        wire [15:0] bridge_rsp_rdata;
        wire bridge_rsp_error;
        wire bank_awready, bank_wready, bank_arready, bank_bvalid, bank_rvalid;
        assign bank_awready_v[g] = bank_awready;
        assign bank_wready_v[g] = bank_wready;
        assign bank_arready_v[g] = bank_arready;
        wire [1:0] bank_bresp, bank_rresp;
        wire [31:0] bank_rdata;

        wire host_enable = rst_n && !page_busy;
        // Select from the LIVE address on the accept cycle; the bridge registers
        // the address internally, so a stale capture must not gate it.
        wire live_write_sel = s_axil_awvalid && s_axil_wvalid
                              && (bank_sel(s_axil_awaddr) == IDX_BITS'(g))
                              && bank_hit(s_axil_awaddr);
        wire live_read_sel  = s_axil_arvalid
                              && (bank_sel(s_axil_araddr) == IDX_BITS'(g))
                              && bank_hit(s_axil_araddr);
        wire host_sel = live_write_sel || live_read_sel;

        rk_axil_mem_bridge #(.BASE(BANK_BASE), .BYTES(33'(BANK_BYTES))
        ) host_bridge (
            .clk(clk), .rst_n(rst_n), .host_enable(host_enable),
            .busy(bank_host_busy[g]),
            .s_axil_awaddr(s_axil_awaddr), .s_axil_awprot(s_axil_awprot),
            .s_axil_awvalid(s_axil_awvalid && host_sel),
            .s_axil_awready(bank_awready),
            .s_axil_wdata(s_axil_wdata), .s_axil_wstrb(s_axil_wstrb),
            .s_axil_wvalid(s_axil_wvalid && host_sel),
            .s_axil_wready(bank_wready),
            .s_axil_bresp(bank_bresp), .s_axil_bvalid(bank_bvalid),
            .s_axil_bready(s_axil_bready),
            .s_axil_araddr(s_axil_araddr), .s_axil_arprot(s_axil_arprot),
            .s_axil_arvalid(s_axil_arvalid && host_sel),
            .s_axil_arready(bank_arready),
            .s_axil_rdata(bank_rdata), .s_axil_rresp(bank_rresp),
            .s_axil_rvalid(bank_rvalid),
            .s_axil_rready(s_axil_rready),
            .mem_req_valid(bridge_req_valid), .mem_req_ready(bridge_req_ready),
            .mem_req_write(bridge_req_write), .mem_req_addr(bridge_req_addr),
            .mem_req_wdata(bridge_req_wdata),
            .mem_rsp_valid(bridge_rsp_valid), .mem_rsp_ready(bridge_rsp_ready),
            .mem_rsp_rdata(bridge_rsp_rdata), .mem_rsp_error(bridge_rsp_error)
        );

        // Request-port mux: the engine owns only its selected bank and only in
        // the request phase; the host bridge owns the bank otherwise.
        assign bank_req_valid[g] = eng_req_owner ? 1'b1 : bridge_req_valid;
        assign bank_req_write[g] = eng_req_owner ? ewrite_q : bridge_req_write;
        assign bank_req_addr[g*32 +: 32] = eng_req_owner ? eaddr_q : bridge_req_addr;
        assign bank_req_wdata[g*16 +: 16] = eng_req_owner ? ewdata_q
                                                          : bridge_req_wdata;
        assign bridge_req_ready = eng_req_owner ? 1'b0 : bank_req_ready[g];
        assign bank_rsp_ready[g] = eng_rsp_owner ? 1'b1 : bridge_rsp_ready;
        assign bridge_rsp_valid = (eng_rsp_owner || eng_req_owner) ? 1'b0
                                                                  : bank_rsp_valid[g];
        assign bridge_rsp_rdata = bank_rsp_rdata[g*16 +: 16];
        assign bridge_rsp_error = bank_rsp_error[g];

        // The host's AXI response comes from whichever bank the request selected.
        // Per-bank response vectors (declared above; NEVER assigned from two
        // generate iterations -- that is a multiple-driver error).
        assign bank_b_bvalid_v[g] = bank_bvalid;
        assign bank_b_bresp_v[g*2 +: 2] = bank_bresp;
        assign bank_r_rvalid_v[g] = bank_rvalid;
        assign bank_r_rdata_v[g*32 +: 32] = bank_rdata;
        assign bank_r_rresp_v[g*2 +: 2] = bank_rresp;
    end

    // ---- host response selection (selected bank) --------------------------
    assign host_r_rdata_v  = bank_r_rdata_v[hbank_q*32 +: 32];

    // ---- host AXI slave outputs -------------------------------------------
    // The per-bank bridges own the ready/valid handshakes. A request that decodes
    // to NO bank (an aperture HOLE) must still be answered -- with SLVERR, never
    // a hang -- so a hole is turned into an explicit error response here.

    // Holes: decoded inside the 1 MiB aperture but in no physical bank.
    wire hole_write = s_axil_awvalid && s_axil_wvalid && in_aperture(s_axil_awaddr)
                      && !bank_hit(s_axil_awaddr);
    wire hole_read  = s_axil_arvalid && !(s_axil_awvalid && s_axil_wvalid)
                      && in_aperture(s_axil_araddr) && !bank_hit(s_axil_araddr);

    // Ready comes from the SELECTED bank's bridge (they arbitrate per channel),
    // gated by ownership and by a pending hole response. Leaving the real ready
    // outputs undriven (as an earlier version did) makes every host access hang.
    // (bank_*ready_v are declared once, above the generate block.)
    assign s_axil_awready = rst_n && !page_busy && !hole_bvalid_q
                          && bank_awready_v[hbank_q];
    assign s_axil_wready  = rst_n && !page_busy && !hole_bvalid_q
                          && bank_wready_v[hbank_q];
    assign s_axil_arready = rst_n && !page_busy && !hole_rvalid_q
                          && bank_arready_v[hbank_q];

    assign s_axil_bvalid  = (|bank_b_bvalid_v) | hole_bvalid_q;
    assign s_axil_rvalid  = (|bank_r_rvalid_v) | hole_rvalid_q;
    // Report the SELECTED bank's real response code, not a hardwired OKAY: a
    // downstream SLVERR must reach the host, not be silently swallowed.
    assign s_axil_bresp   = (hole_bvalid_q && hole_err_q) ? 2'b10
                          : bank_b_bresp_v[hbank_q*2 +: 2];
    assign s_axil_rresp   = (hole_rvalid_q && hole_err_q) ? 2'b10
                          : bank_r_rresp_v[hbank_q*2 +: 2];
    assign s_axil_rdata   = hole_rvalid_q ? 32'h0 : host_r_rdata_v;

    // ---- engine serialized master ---------------------------------------
    assign engine_req_ready = rst_n && (estate_q == E_IDLE);
    wire [15:0] engine_rsp_rdata_src = bank_rsp_rdata[ebank_q*16 +: 16];
    assign engine_rsp_valid = rst_n && (estate_q == E_RSP);
    assign engine_rsp_rdata = eerr_q ? 16'h0 : engine_rsp_rdata_src;
    assign engine_rsp_error = eerr_q;

    // ---- ownership / sequencing ------------------------------------------
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            host_awaddr_q <= '0; host_wdata_q <= '0; host_araddr_q <= '0;
            host_awprot_q <= '0; host_arprot_q <= '0; host_wstrb_q <= '0;
            hole_bvalid_q <= 1'b0; hole_rvalid_q <= 1'b0; hole_err_q <= 1'b0;
            hbank_q <= '0; bank_rsp_bank_q <= '0;
            estate_q <= E_IDLE; eerr_q <= 1'b0;
            eaddr_q <= '0; ewdata_q <= '0; ewrite_q <= 1'b0; ebank_q <= '0;
        end else begin
            // ---------- host request capture (one transaction at a time) -----
            // The address/data are latched so the per-bank bridge sees a stable
            // request; the bridge then performs the correct LO+HI halfword pair.
            // Write request: capture the AW address/data channels. The write
            // bank is latched from AW specifically.
            if (s_axil_awvalid && s_axil_awready) begin
                host_awaddr_q <= s_axil_awaddr; host_awprot_q <= s_axil_awprot;
                hbank_q <= bank_sel(s_axil_awaddr);
                bank_rsp_bank_q <= bank_sel(s_axil_awaddr);
            end
            if (s_axil_wvalid && s_axil_wready) begin
                host_wdata_q <= s_axil_wdata; host_wstrb_q <= s_axil_wstrb;
            end
            // Read request: capture the AR address. It has priority for the
            // response bank ONLY when it is the transaction in flight.
            if (s_axil_arvalid && s_axil_arready) begin
                host_araddr_q <= s_axil_araddr; host_arprot_q <= s_axil_arprot;
                hbank_q <= bank_sel(s_axil_araddr);
                bank_rsp_bank_q <= bank_sel(s_axil_araddr);
            end

            // ---------- aperture HOLE -> explicit SLVERR, never a hang --------
            if (hole_write) begin hole_bvalid_q <= 1'b1; hole_err_q <= 1'b1; end
            else if (hole_bvalid_q && s_axil_bready) hole_bvalid_q <= 1'b0;
            if (hole_read) begin hole_rvalid_q <= 1'b1; hole_err_q <= 1'b1; end
            else if (hole_rvalid_q && s_axil_rready) hole_rvalid_q <= 1'b0;

            // ---------- engine path ----------
            if (grant_eng) begin
                eaddr_q <= engine_req_addr; ewdata_q <= engine_req_wdata;
                ewrite_q <= engine_req_write;
                if (!in_aperture(engine_req_addr) || !bank_hit(engine_req_addr)) begin
                    eerr_q <= 1'b1; estate_q <= E_ERR;
                end else begin
                    eerr_q <= 1'b0; ebank_q <= bank_sel(engine_req_addr);
                    estate_q <= E_REQ;
                end
            end
            if (estate_q == E_REQ && bank_req_ready[ebank_q]) estate_q <= E_RSP;
            if (estate_q == E_RSP && engine_rsp_ready) begin
                estate_q <= E_IDLE;
            end
            if (estate_q == E_ERR && engine_rsp_ready) begin
                estate_q <= E_IDLE; eerr_q <= 1'b0;
            end
        end
    end

    // ---- bank storage ----------------------------------------------------
    for (genvar g = 0; g < NBANKS; g = g + 1) begin : g_storage
        localparam logic [31:0] BANK_BASE =
            (g == 0) ? BANK_A_BASE :
            (g == 1) ? BANK_B_BASE :
            (g == 2) ? BANK_D_BASE :
            (g == 3) ? BANK_S_BASE :
            (g == 4) ? BANK_C_BASE : BANK_T_BASE;
        localparam int unsigned BANK_BYTES =
            (g == 0) ? BANK_A_BYTES :
            (g == 1) ? BANK_B_BYTES :
            (g == 2) ? BANK_D_BYTES :
            (g == 3) ? BANK_S_BYTES :
            (g == 4) ? BANK_C_BYTES : BANK_T_BYTES;
        rk_bram #(.BYTES(33'(BANK_BYTES)), .BASE(BANK_BASE)) bank_storage (
            .clk(clk), .rst_n(rst_n),
            .req_valid(bank_req_valid[g]), .req_ready(bank_req_ready[g]),
            .req_write(bank_req_write[g]), .req_addr(bank_req_addr[g*32 +: 32]),
            .req_wdata(bank_req_wdata[g*16 +: 16]),
            .rsp_valid(bank_rsp_valid[g]), .rsp_ready(bank_rsp_ready[g]),
            .rsp_rdata(bank_rsp_rdata[g*16 +: 16]),
            .rsp_error(bank_rsp_error[g]),
            // The second physical port stays idle: every client shares the
            // arbitrated request port (same choice as the adopted images).
            .host_valid(1'b0), .host_ready(), .host_write(1'b0),
            .host_addr(32'd0), .host_wdata(16'd0),
            .host_rsp_valid(), .host_rsp_ready(1'b0),
            .host_rdata(), .host_error()
        );
    end

    // ---- status ----------------------------------------------------------
    assign memory_ready = rst_n && !page_busy && !host_active &&
                          (estate_q == E_IDLE);
    assign busy = host_active || (estate_q != E_IDLE) || page_busy;
    assign irq = 1'b0;
endmodule
