# Offline packaging only. No target connection, flash operation or boot.
if {$argc != 2} {error "expected source bitstream and fresh output directory"}
lassign $argv bit out
set bit [file normalize $bit]
set expected d627b7155c4a4ad6b948424fbd28240a666ea6071bfe8c5d5b19f7da051b0031
if {[lindex [exec sha256sum -- $bit] 0] ne $expected} {error "unreviewed CH1 bitstream"}
if {[file exists $out]} {error "output already exists: $out"}
file mkdir $out
set mcs [file join $out ch1-user2-candidate.mcs]
write_cfgmem -format mcs -size 64 -interface BPIx16 -loadbit [list up 0x0 $bit] -file $mcs
puts "OFFLINE_CANDIDATE [exec sha256sum -- $mcs]"
exit
