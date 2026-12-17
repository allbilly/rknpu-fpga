// Two deterministic llama.cpp scheduler evaluations, one process per backend.
#include "llama.h"
#include "ggml-backend.h"
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstring>

static bool trace(ggml_tensor *t, bool ask, void *phase) {
    if (ask && t->op == GGML_OP_MUL_MAT) {
        std::fprintf(stderr, "MUL_MAT %d %s %s %s\n", *static_cast<int *>(phase),
                     t->name, t->src[0]->name,
                     t->buffer ? ggml_backend_buffer_name(t->buffer) : "unknown");
    }
    return false;
}

int main(int argc, char **argv) {
    if (argc != 3 || (std::strcmp(argv[1], "cpu") && std::strcmp(argv[1], "fpga")))
        return 2;
    auto reg = ggml_backend_reg_by_name("FreeRKNPU");
    if (!std::strcmp(argv[1], "cpu")) {
        if (reg) ggml_backend_unload(reg);
        if (ggml_backend_reg_by_name("FreeRKNPU")) return 2;
    } else if (!reg) return 2;
    llama_backend_init();
    // Keep the shared device alive across temporary model-loader probes.
    ggml_backend_t owner = nullptr;
    if (!std::strcmp(argv[1], "fpga")) {
        owner = ggml_backend_init_by_name("FreeRKNPU", nullptr);
        if (!owner) return 1;
    }
    auto mp = llama_model_default_params();
    mp.n_gpu_layers = 0;
    mp.load_mode = LLAMA_LOAD_MODE_NONE;
    auto model = llama_model_load_from_file(argv[2], mp);
    if (!model) return 1;
    auto vocab = llama_model_get_vocab(model);
    if (llama_vocab_n_tokens(vocab) != 512) return 1;
    int phase = 0;
    auto cp = llama_context_default_params();
    cp.n_ctx = cp.n_batch = cp.n_ubatch = 64;
    cp.n_threads = cp.n_threads_batch = 1;
    cp.cb_eval = trace;
    cp.cb_eval_user_data = &phase;
    auto ctx = llama_init_from_model(model, cp);
    if (!ctx) return 1;
    llama_token tokens[64];
    const char prompt[] = "Once upon a time";
    int count = llama_tokenize(vocab, prompt, sizeof(prompt)-1, tokens, 64, true, false);
    if (count < 2 || count >= 64) return 1;
    auto batch = llama_batch_ext_init(ctx);
    if (!batch) return 1;
    llama_pos pos = 0;
    for (; phase < 2; ++phase) {
        llama_batch_ext_clear(batch);
        for (int i = 0; i < count; ++i, ++pos) {
            int idx = llama_batch_ext_add_token(batch, 0, tokens[i]);
            if (idx < 0) return 1;
            llama_batch_ext_set_pos(batch, idx, &pos);
        }
        llama_batch_ext_set_output_logits(batch, count-1, true);
        if (llama_process(ctx, LLAMA_PROCESS_TYPE_DECODE, batch)) return 1;
        const float *x = llama_get_logits_ith(ctx, -1);
        if (!x) return 1;
        for (int i = 0; i < 512; ++i)
            if (!std::isfinite(x[i])) return 1;
        tokens[0] = std::max_element(x, x+512) - x;
        std::printf("LOGITS %d %d %d", phase, count, tokens[0]);
        for (int i = 0; i < 512; ++i) std::printf(" %.9g", x[i]);
        std::puts("");
        std::fflush(stdout);
        count = 1;
    }
    llama_batch_ext_free(batch);
    llama_free(ctx);
    llama_model_free(model);
    if (owner) ggml_backend_free(owner);
    llama_backend_free();
}
