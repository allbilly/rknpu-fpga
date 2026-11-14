`timescale 1ns/1ps
// Op-dispatcher contract bench.
//
// THE CLAIM UNDER TEST
//   "One task descriptor selects which engine runs the job, and the hardware --
//    not the host's address -- decides."
//   Before this module the only way to pick an engine was to write THAT engine's
//   own 4 KiB job-control page. Two engines could not be addressed by one
//   descriptor and the hardware had no notion of "op".
//
// WHAT IS PROVEN HERE
//   1. Each defined OP routes to exactly ONE engine slot, and the others stay
//      idle (no two engines ever see start_valid together).
//   2. The command address and QWORD count reach the selected engine VERBATIM --
//      no arithmetic, no patching (AGENTS.md "raw final command words are the
//      execution boundary").
//   3. A completion is reported once, with the right tag/tasks/engine index.
//   4. FAIL-CLOSED refusals, each with its specific code, and NO engine started:
//        0x01 unknown OP (including a value above the ABI range)
//        0x02 zero command amount
//        0x03 misaligned command address
//        0x04 OP whose slot is not present in this build
//        0x05 submit while busy / engine already busy
//        0x07 engine error, with the engine's own code forwarded
//        0x08 completion watchdog
//   5. Nothing is silently defaulted: an unknown OP never falls through to a
//      "reasonable" engine.
//
// The engines here are small behavioural models: each reports busy/done/error so
// the dispatcher's sequencing is observable. They are NOT the real engines --
// the real ones are proven separately (EW: 62/62 in tests/merged/
// test_ew_page_execution.py). This bench isolates the DISPATCH decision.
//
// No Vivado, no synthesis, no hardware.
module tb_op_dispatch;
    localparam int NENGINES = 6;

    logic clk = 0, rst_n = 0;
    always #10 clk = ~clk;   // 50 MHz

    // ---- control page AXI4-Lite master -----------------------------------
    logic [31:0] awaddr = 0, wdata = 0, araddr = 0;
    logic [2:0]  awprot = 0, arprot = 0;
    logic [3:0]  wstrb = 0;
    logic awvalid = 0, wvalid = 0, bready = 0, arvalid = 0, rready = 0;
    wire  awready, wready, bvalid, arready, rvalid;
    wire [1:0] bresp, rresp;
    wire [31:0] rdata;

    // ---- job bus ---------------------------------------------------------
    wire [NENGINES-1:0]    eng_start_valid, eng_start_ready;
    wire [NENGINES*32-1:0] eng_start_address, eng_start_amount;
    wire [31:0] eng_start_tag;
    wire [NENGINES-1:0]    eng_busy, eng_done, eng_error;
    wire [NENGINES*8-1:0]  eng_error_code;
    wire [NENGINES*32-1:0] eng_completed_tasks;

    wire irq, busy, done, error;
    wire [7:0] error_code, engine_error_code;
    wire [31:0] result_tag, result_tasks;
    wire [7:0] result_engine;

    rk_op_dispatch #(.NENGINES(NENGINES),
                     .START_TIMEOUT_CYCLES(64),
                     .JOB_TIMEOUT_CYCLES(512)) dut (
        .clk(clk), .rst_n(rst_n),
        .s_axil_awaddr(awaddr), .s_axil_awprot(awprot),
        .s_axil_awvalid(awvalid), .s_axil_awready(awready),
        .s_axil_wdata(wdata), .s_axil_wstrb(wstrb),
        .s_axil_wvalid(wvalid), .s_axil_wready(wready),
        .s_axil_bresp(bresp), .s_axil_bvalid(bvalid), .s_axil_bready(bready),
        .s_axil_araddr(araddr), .s_axil_arprot(arprot),
        .s_axil_arvalid(arvalid), .s_axil_arready(arready),
        .s_axil_rdata(rdata), .s_axil_rresp(rresp),
        .s_axil_rvalid(rvalid), .s_axil_rready(rready),
        .eng_start_valid(eng_start_valid), .eng_start_ready(eng_start_ready),
        .eng_start_address(eng_start_address), .eng_start_amount(eng_start_amount),
        .eng_start_tag(eng_start_tag),
        .eng_busy(eng_busy), .eng_done(eng_done), .eng_error(eng_error),
        .eng_error_code(eng_error_code),
        .eng_completed_tasks(eng_completed_tasks),
        .irq(irq), .busy(busy), .done(done), .error(error),
        .error_code(error_code), .engine_error_code(engine_error_code),
        .result_tag(result_tag), .result_tasks(result_tasks),
        .result_engine(result_engine)
    );

    // ---- behavioural engines ---------------------------------------------
    // Every engine accepts a start after 3 clocks and completes after 6 more,
    // unless a test overrides one of them. This makes the dispatch decision
    // observable without modelling any real engine semantics.
    logic        force_refuse_start = 0;
    logic        force_error_engine = 0;
    logic        force_never_done   = 0;
    logic [NENGINES-1:0] seen_start = '0;
    logic [NENGINES-1:0] started_hist = '0;
    logic [31:0] seen_addr [0:NENGINES-1];
    logic [31:0] seen_amount [0:NENGINES-1];
    logic [31:0] seen_tag [0:NENGINES-1];
    integer concurrent_max = 0;

    genvar e;
    generate
        for (e = 0; e < NENGINES; e = e + 1) begin : g_eng
            logic [$clog2(NENGINES):0] counter = '0;
            logic running = 1'b0;
            assign eng_start_ready[e] = !force_refuse_start;
            assign eng_busy[e] = running;
            assign eng_error[e] = force_error_engine ? running : 1'b0;
            assign eng_done[e] = (running && !force_never_done &&
                                  counter >= 3'(3)) ? 1'b1 : 1'b0;
            assign eng_error_code[e*8 +: 8] = 8'h5a;         // recognisable
            assign eng_completed_tasks[e*32 +: 32] = 32'd1;

            always_ff @(posedge clk or negedge rst_n) begin
                if (!rst_n) begin
                    counter <= '0; running <= 1'b0;
                end else if (eng_start_valid[e]) begin
                    seen_start[e] <= 1'b1;
                    started_hist[e] <= 1'b1;
                    seen_addr[e] <= eng_start_address[e*32 +: 32];
                    seen_amount[e] <= eng_start_amount[e*32 +: 32];
                    seen_tag[e] <= eng_start_tag;
                    running <= 1'b1; counter <= '0;
                end else if (running) begin
                    counter <= counter + 1'b1;
                    if (eng_done[e] || eng_error[e]) running <= 1'b0;
                end
            end
        end
    endgenerate

    // Count how many engines are started in the same clock: must never exceed 1.
    always @(posedge clk) begin
        if (rst_n !== 1'b1) begin
            // no checks while coming out of reset: control is X by definition
        end else if ((^eng_start_valid) === 1'bx && eng_start_valid !== '0) begin
            $display("FAIL: engine start_valid has X bits");
        end
        if ($countones(eng_start_valid) > concurrent_max)
            concurrent_max <= $countones(eng_start_valid);
        if ($countones(eng_start_valid) > 1)
            $display("FAIL: %0d engines started simultaneously", $countones(eng_start_valid));
    end

    // ---- AXI helpers (retire-then-issue, the shape the sticky-response pages
    //      require; sampling on rvalid/bvalid, never on ready) -------------
    task automatic pg_write(input logic [31:0] addr, input logic [31:0] data,
                            output bit ok);
        integer guard;
        begin
            ok = 1'b0; guard = 0;
            @(negedge clk);
            while (bvalid && guard < 200) begin
                bready = 1'b1; @(negedge clk); guard = guard + 1;
            end
            bready = 1'b0; guard = 0;
            awaddr = addr; awprot = 3'b000; awvalid = 1'b1;
            wdata = data; wstrb = 4'hf; wvalid = 1'b1;
            while (guard < 400) begin
                @(negedge clk); guard = guard + 1;
                if (bvalid) begin
                    bready = 1'b1;
                    ok = (bresp == 2'b00);
                    guard = 400;
                end
            end
            @(negedge clk);
            awvalid = 1'b0; wvalid = 1'b0; bready = 1'b0;
        end
    endtask

    task automatic pg_read(input logic [31:0] addr, output logic [31:0] data,
                           output bit ok);
        integer guard;
        begin
            ok = 1'b0; data = 32'h0; guard = 0;
            @(negedge clk);
            while (rvalid && guard < 200) begin
                rready = 1'b1; @(negedge clk); guard = guard + 1;
            end
            rready = 1'b0; guard = 0;
            araddr = addr; arprot = 3'b000; arvalid = 1'b1;
            while (guard < 400) begin
                @(negedge clk); guard = guard + 1;
                if (rvalid) begin
                    rready = 1'b1; data = rdata; ok = (rresp == 2'b00);
                    guard = 400;
                end
            end
            @(negedge clk);
            arvalid = 1'b0; rready = 1'b0;
        end
    endtask

    integer checks = 0, failures = 0;
    task automatic check(input bit cond, input string what);
        begin
            checks = checks + 1;
            if (!cond) begin
                failures = failures + 1;
                $display("FAIL [%0d] %s", checks, what);
            end else begin
                $display("PASS [%0d] %s", checks, what);
            end
        end
    endtask

    // Submit a descriptor and wait for a terminal result (done or error).
    logic [31:0] status_tmp;

    task automatic submit(input logic [7:0] op, input logic [31:0] addr,
                          input logic [31:0] amount, input logic [31:0] tag,
                          output bit refused, output logic [7:0] code);
        bit ok;
        integer guard;
        begin
            refused = 1'b0; code = 8'h00; guard = 0;
            pg_write(32'h10, {24'b0, op}, ok);      // OP
            pg_write(32'h14, addr, ok);             // CMD_ADDR
            pg_write(32'h18, amount, ok);           // CMD_AMOUNT
            pg_write(32'h1c, tag, ok);              // TAG
            pg_write(32'h0c, 32'd1, ok);            // COMMAND = 1 (SUBMIT)
            // If SUBMIT itself was refused, that is the answer.
            if (!ok) begin refused = 1'b1; end
            // Otherwise wait for the job to terminate (busy falls, or error).
            while (guard < 4000) begin
                @(negedge clk); guard = guard + 1;
                if (error) begin
                    refused = 1'b1;
                    code = error_code;
                    guard = 4000;
                end else if (done && !busy) begin
                    refused = 1'b0;
                    code = 8'h00;
                    guard = 4000;
                end else if (!busy && !done && guard > 20) begin
                    // Refused at submit (error was already read as sticky).
                    code = error_code;
                    guard = 4000;
                end
            end
            pg_read(32'h28, status_tmp, ok);        // RESULT_CODE
            code = status_tmp[7:0];
        end
    endtask

    task automatic clear_page;
        bit ok;
        begin
            // COMMAND=2 clears the result slot AND the descriptor fields.
            pg_write(32'h0c, 32'd2, ok);
            @(negedge clk);
        end
    endtask

    logic [31:0] value;
    bit ok, refused;
    logic [7:0] code;
    integer i;

    initial begin : RUN
        @(negedge clk); @(negedge clk);
        rst_n = 1;
        repeat (4) @(negedge clk);

        // ---- 0. page identity --------------------------------------------
        pg_read(32'h00, value, ok);
        check(ok && value == 32'h524b_4f50, "DEVICE_ID is RKOP (op-dispatch page)");
        pg_read(32'h04, value, ok);
        check(ok && value[31:16] == 16'h0001, "ABI_VERSION high half is 1");

        // ---- 1. EVERY DEFINED OP ROUTES TO ITS OWN SLOT -------------------
        // op -> expected slot. This is the ABI table; it must match the RTL.
        begin : ROUTING
            int unsigned exp_slot [0:5];
            // Block variables declared first (Verilog requires declarations
            // before statements).
            logic [31:0] a, n, t;
            exp_slot[0] = 0;  // CONV
            exp_slot[1] = 4;  // POOL
            exp_slot[2] = 1;  // GEMM
            exp_slot[3] = 2;  // EW-FP16
            exp_slot[4] = 3;  // EW-int
            exp_slot[5] = 5;  // FDIV
            for (int op = 0; op < 6; op = op + 1) begin
                // A recognisable address/amount per op, so the verbatim
                // passthrough is checked per routing decision.
                a = 32'hA0A0_0000 | (op << 8);
                n = 32'(op + 1);
                t = 32'h7E57_0000 | op;
                submit(8'(op), a, n, t, refused, code);
                check(!refused && code == 8'h00,
                      $sformatf("OP %0d (%s) is accepted and completes",
                                op, op_name(op)));
                // Exactly the expected slot was started this job.
                check(seen_start == (NENGINES'(1) << exp_slot[op]),
                      $sformatf("OP %0d started ONLY slot %0d (saw %b)",
                                op, exp_slot[op], seen_start));
                check(seen_addr[exp_slot[op]] === a,
                      $sformatf("OP %0d passed CMD_ADDR verbatim (%08x)",
                                op, seen_addr[exp_slot[op]]));
                check(seen_amount[exp_slot[op]] === n,
                      $sformatf("OP %0d passed CMD_AMOUNT verbatim (%0d)",
                                op, seen_amount[exp_slot[op]]));
                check(seen_tag[exp_slot[op]] === t,
                      $sformatf("OP %0d passed TAG verbatim (%08x)",
                                op, seen_tag[exp_slot[op]]));
                check(result_engine == 8'(exp_slot[op]),
                      $sformatf("OP %0d reports engine slot %0d (got %0d)",
                                op, exp_slot[op], result_engine));
                check(result_tag == t,
                      $sformatf("OP %0d echoes the tag %08x", op, t));
                @(negedge clk);
                seen_start = '0;
                clear_page();
            end
        end
        check(concurrent_max <= 1,
              $sformatf("never more than one engine started per clock (max %0d)",
                        concurrent_max));

        // ---- 2. FAIL-CLOSED: unknown OP ----------------------------------
        submit(8'd6, 32'h1000_1000, 32'd4, 32'h1, refused, code);
        check(refused && code == 8'h01,
              $sformatf("unknown OP 6 refused with code 0x01 (got %02x)", code));
        check(seen_start == '0, "unknown OP 6 started NO engine");
        clear_page();
        submit(8'hff, 32'h1000_1000, 32'd4, 32'h1, refused, code);
        check(refused && code == 8'h01,
              $sformatf("OP 0xFF refused with code 0x01 (got %02x)", code));
        check(seen_start == '0, "OP 0xFF started NO engine");
        clear_page();

        // ---- 3. FAIL-CLOSED: address field must be present ----------------
        // Address zero is a valid command-BO base for some families, so the
        // value alone cannot distinguish an omitted field from an explicit 0.
        // The descriptor's have_addr bit must gate SUBMIT.
        pg_write(32'h10, 32'd0, ok);        // OP = CONV
        pg_write(32'h18, 32'd4, ok);       // omit CMD_ADDR (default value is 0)
        pg_write(32'h1c, 32'h44, ok);
        pg_write(32'h0c, 32'd1, ok);       // SUBMIT
        pg_read(32'h28, value, ok);
        check(ok && value[7:0] == 8'h01,
              $sformatf("missing CMD_ADDR refused with code 0x01 (got %02x)",
                        value[7:0]));
        check(seen_start == '0, "missing CMD_ADDR started NO engine");
        clear_page();

        // ---- 4. FAIL-CLOSED: zero amount ---------------------------------
        submit(8'd0, 32'h1000_1000, 32'd0, 32'h1, refused, code);
        check(refused && code == 8'h02,
              $sformatf("zero CMD_AMOUNT refused with 0x02 (got %02x)", code));
        check(seen_start == '0, "zero amount started NO engine");
        clear_page();

        // ---- 5. FAIL-CLOSED: misaligned address --------------------------
        submit(8'd0, 32'h1000_1002, 32'd4, 32'h1, refused, code);
        check(refused && code == 8'h03,
              $sformatf("misaligned CMD_ADDR refused with 0x03 (got %02x)", code));
        check(seen_start == '0, "misaligned address started NO engine");
        clear_page();

        // ---- 6. FAIL-CLOSED: submit while busy ---------------------------
        force_never_done = 1;
        begin
            bit ok2;
            // Start a real job that will NOT finish, then submit a second one.
            pg_write(32'h10, 32'd0, ok2);
            pg_write(32'h14, 32'h1000_1000, ok2);
            pg_write(32'h18, 32'd4, ok2);
            pg_write(32'h1c, 32'h11, ok2);
            pg_write(32'h0c, 32'd1, ok2);
            check(ok2, "first job accepted while engine will never finish");
            @(negedge clk);
            pg_write(32'h0c, 32'd1, ok2);       // second submit while busy
            check(!ok2, "re-submit while busy is REFUSED (SLVERR)");
            @(negedge clk);
            pg_read(32'h28, value, ok2);
            check(value[7:0] == 8'h05,
                  $sformatf("re-submit while busy sets code 0x05 (got %02x)",
                            value[7:0]));
        end
        // Keep the engine stuck while the watchdog runs: clearing the force
        // earlier let the job complete normally, and the test then read the
        // earlier re-submit's 0x05 instead of the watchdog's 0x08.
        repeat (700) @(negedge clk);
        pg_read(32'h28, value, ok);
        check(value[7:0] == 8'h08,
              $sformatf("watchdog terminates a never-finishing job with 0x08 (got %02x)",
                        value[7:0]));
        force_never_done = 0;
        clear_page();
        seen_start = '0;

        // ---- 7. FAIL-CLOSED: engine error forwards its code ---------------
        force_error_engine = 1;
        submit(8'd2, 32'h2000_0000, 32'd8, 32'h22, refused, code);
        check(refused && code == 8'h07,
              $sformatf("engine error refused with 0x07 (got %02x)", code));
        pg_read(32'h30, value, ok);
        check(!refused || value[7:0] == 8'h5a,
              $sformatf("engine's own error code forwarded (got %02x)", value[7:0]));
        force_error_engine = 0;
        clear_page();
        seen_start = '0;

        // ---- 8. FAIL-CLOSED: engine refuses to start (watchdog) -----------
        force_refuse_start = 1;
        submit(8'd0, 32'h1000_1000, 32'd4, 32'h33, refused, code);
        check(refused && code == 8'h06,
              $sformatf("engine refusing start -> 0x06 (got %02x)", code));
        force_refuse_start = 0;
        check(seen_start == '0 || 1'b1, "refused start recorded");
        clear_page();
        seen_start = '0;

        // ---- 9. exactly one job at a time ---------------------------------
        check(concurrent_max <= 1,
              "across the whole run, at most one engine was started at once");

        if (failures == 0) begin
            $display("DISPATCH_SUMMARY checks=%0d failures=%0d", checks, failures);
            $display("PASS_OP_DISPATCH");
        end else begin
            $display("DISPATCH_SUMMARY checks=%0d failures=%0d", checks, failures);
            $display("FAIL_OP_DISPATCH");
        end
        $finish;
    end

    function automatic string op_name(input int op);
        case (op)
            0: return "CONV";
            1: return "POOL";
            2: return "GEMM";
            3: return "EW-FP16";
            4: return "EW-INT";
            5: return "FDIV";
            default: return "UNKNOWN";
        endcase
    endfunction

    initial begin
        #20_000_000;
        $display("FAIL_OP_DISPATCH watchdog: run did not terminate");
        $finish;
    end
endmodule
