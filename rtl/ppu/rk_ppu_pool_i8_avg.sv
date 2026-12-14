// SPDX-License-Identifier: MIT
`timescale 1ns/1ps
// Dedicated INT8 Q16 average leaf for the captured C16 2x2/stride-2 and
// 3x3/stride-3 profiles.
//
// Semantics are the frozen captures: one surface is KH*KW atoms of 16 signed
// INT8 lanes; every lane output is sum(window) / (KH*KW), signed truncation
// toward zero. The capture sums are exact multiples of the area, so truncation
// and floor agree; this leaf keeps the int_avg truncation rule and records it
// as candidate behaviour.
//
// Why a separate leaf: the parameterised rk_ppu_pool_int_avg accumulator path
// reproduced the int16 captures on hardware but the int8 instance lost an input
// atom / never presented its single output (page 14). This implementation
// stores the whole surface in a small register array, computes the average once
// on the final handshake, and then holds one output atom until out_ready. There
// is no EMIT self-loop and no combinational valid/ready feedback.
//
// The atom handshake is deliberately two-cycle: the leaf latches a presented
// atom into `pending_atom_q`, then acknowledges it on the next cycle. The
// skid keeps `m_valid` high until that registered ack, so the count/array
// update never samples a valid that changes on the same edge.
(* keep_hierarchy = "yes", dont_touch = "true" *)
module rk_ppu_pool_i8_avg #(
    parameter integer KH = 2,
    parameter integer KW = 2
) (
    input  logic         clk,
    input  logic         rst_n,
    input  logic         in_valid,
    output logic         in_ready,
    input  logic [127:0] in_atom,
    output logic         out_valid,
    input  logic         out_ready,
    output logic [127:0] out_atom,
    output logic         out_last
);
    localparam int unsigned ELEM_W = 8;
    localparam int unsigned LANES = 16;
    localparam int unsigned ATOMS = KH * KW;
    localparam int unsigned SUM_W = ELEM_W + $clog2(ATOMS + 1);
    localparam int unsigned COUNT_BITS = (ATOMS <= 1) ? 1 : $clog2(ATOMS);
    localparam logic signed [SUM_W-1:0] AREA = SUM_W'(ATOMS);

    logic [127:0] atoms [0:ATOMS-1];
    logic [COUNT_BITS-1:0] count_q;
    logic collecting_q, out_valid_q;
    logic [127:0] out_atom_q;
    logic accept_q;
    logic [127:0] pending_atom_q;

    // The skid's m_ready is the registered ack, not the raw capacity. This is
    // what keeps the skid valid stable across the count-update edge.
    assign in_ready  = rst_n && accept_q;
    assign out_valid = out_valid_q;
    assign out_atom  = out_atom_q;
    assign out_last  = out_valid_q;

    wire accept_now = in_valid && rst_n && collecting_q && !out_valid_q &&
                      !accept_q;

    // Average the ATOMS-1 previously stored atoms plus the current final atom.
    // Only called on the final handshake, so `atoms[ATOMS-1]` is not read here.
    function automatic logic [127:0] atom_average(input logic [127:0] current);
        logic signed [SUM_W-1:0] sum;
        logic signed [SUM_W-1:0] quotient;
        begin
            for (int lane = 0; lane < LANES; lane = lane + 1) begin
                sum = '0;
                for (int a = 0; a < ATOMS - 1; a = a + 1)
                    sum = sum + $signed(atoms[a][lane*ELEM_W +: ELEM_W]);
                sum = sum + $signed(current[lane*ELEM_W +: ELEM_W]);
                quotient = sum / AREA;
                atom_average[lane*ELEM_W +: ELEM_W] = quotient[ELEM_W-1:0];
            end
        end
    endfunction

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            // Reset the whole stored surface explicitly. Leaving the array
            // unreset inside an asynchronous-reset block let synthesis infer a
            // shared set/reset topology and, in the unified hierarchy, rewrite
            // count_q's clear with unrelated data terms (Synth 8-7137).
            for (int a = 0; a < ATOMS; a = a + 1)
                atoms[a] <= '0;
            count_q <= '0;
            collecting_q <= 1'b1;
            out_valid_q <= 1'b0;
            out_atom_q <= 128'b0;
            accept_q <= 1'b0;
            pending_atom_q <= 128'b0;
        end else begin
            if (out_valid_q && out_ready)
                out_valid_q <= 1'b0;

            // Latch the presented atom. The skid holds m_valid until the
            // registered ack below is asserted, so this edge is race-free.
            if (accept_now) begin
                pending_atom_q <= in_atom;
                accept_q <= 1'b1;
            end

            // One cycle later, consume the latched atom. Everything here is
            // driven by leaf registers, never by a same-edge skid valid.
            if (accept_q) begin
                accept_q <= 1'b0;
                atoms[count_q] <= pending_atom_q;
                if (count_q == COUNT_BITS'(ATOMS - 1)) begin
                    collecting_q <= 1'b0;
                    count_q <= '0;
                    out_atom_q <= atom_average(pending_atom_q);
                    out_valid_q <= 1'b1;
                end else begin
                    count_q <= count_q + 1'b1;
                end
            end
        end
    end
endmodule
