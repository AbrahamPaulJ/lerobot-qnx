/* Golden test: run the exported ACT policy with ONNX Runtime (C API) on QNX and compare against PyTorch.
 * Plain C on purpose: ONNX Runtime from QNX's apk repo carries its own libc++ (libc++.so.1); a C++ caller built
 * with the SDP links libc++.so.2, and two C++ runtimes in one process crash on the first internal exception.
 * usage: ort_golden <model.onnx> <golden_dir>   (golden_dir holds image.f32, state.f32, actions.f32)
 */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#include <onnxruntime_c_api.h>

static const OrtApi* ort;

#define CHECK(expr)                                                                   \
    do {                                                                              \
        OrtStatus* _s = (expr);                                                       \
        if (_s) {                                                                     \
            fprintf(stderr, "%s:%d %s: %s\n", __FILE__, __LINE__, #expr,              \
                    ort->GetErrorMessage(_s));                                        \
            ort->ReleaseStatus(_s);                                                   \
            exit(1);                                                                  \
        }                                                                             \
    } while (0)

static float* load(const char* dir, const char* name, size_t* n) {
    char path[512];
    snprintf(path, sizeof path, "%s/%s", dir, name);
    FILE* f = fopen(path, "rb");
    if (!f) { perror(path); exit(2); }
    fseek(f, 0, SEEK_END);
    long bytes = ftell(f);
    fseek(f, 0, SEEK_SET);
    float* v = malloc((size_t)bytes);
    if (!v || fread(v, 1, (size_t)bytes, f) != (size_t)bytes) { fprintf(stderr, "read %s failed\n", path); exit(2); }
    fclose(f);
    *n = (size_t)bytes / sizeof(float);
    return v;
}

static double now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1e3 + ts.tv_nsec / 1e6;
}

int main(int argc, char** argv) {
    if (argc != 3) { fprintf(stderr, "usage: %s model.onnx golden_dir\n", argv[0]); return 2; }
    ort = OrtGetApiBase()->GetApi(ORT_API_VERSION);
    if (!ort) { fprintf(stderr, "ONNX Runtime API version %d not available\n", ORT_API_VERSION); return 1; }

    size_t n_img, n_st, n_exp;
    float* image = load(argv[2], "image.f32", &n_img);
    float* state = load(argv[2], "state.f32", &n_st);
    float* expect = load(argv[2], "actions.f32", &n_exp);

    OrtEnv* env;
    CHECK(ort->CreateEnv(ORT_LOGGING_LEVEL_ERROR, "ort_golden", &env));
    OrtSessionOptions* so;
    CHECK(ort->CreateSessionOptions(&so));
    CHECK(ort->SetIntraOpNumThreads(so, 1));
    OrtSession* session;
    double t0 = now_ms();
    CHECK(ort->CreateSession(env, argv[1], so, &session));
    double t_load = now_ms() - t0;

    OrtMemoryInfo* mem;
    CHECK(ort->CreateCpuMemoryInfo(OrtArenaAllocator, OrtMemTypeDefault, &mem));
    const int64_t img_shape[] = {1, 3, 480, 640};
    const int64_t st_shape[] = {1, (int64_t)n_st};
    OrtValue* inputs[2] = {NULL, NULL};
    CHECK(ort->CreateTensorWithDataAsOrtValue(mem, image, n_img * sizeof(float), img_shape, 4,
                                              ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT, &inputs[0]));
    CHECK(ort->CreateTensorWithDataAsOrtValue(mem, state, n_st * sizeof(float), st_shape, 2,
                                              ONNX_TENSOR_ELEMENT_DATA_TYPE_FLOAT, &inputs[1]));
    const char* in_names[] = {"image", "state"};
    const char* out_names[] = {"actions"};
    OrtValue* output = NULL;
    t0 = now_ms();
    CHECK(ort->Run(session, NULL, in_names, (const OrtValue* const*)inputs, 2, out_names, 1, &output));
    double t_run = now_ms() - t0;

    float* got;
    CHECK(ort->GetTensorMutableData(output, (void**)&got));
    OrtTensorTypeAndShapeInfo* info;
    CHECK(ort->GetTensorTypeAndShape(output, &info));
    size_t n;
    CHECK(ort->GetTensorShapeElementCount(info, &n));
    if (n != n_exp) { fprintf(stderr, "size mismatch %zu vs %zu\n", n, n_exp); return 1; }

    double max_diff = 0;
    for (size_t i = 0; i < n; ++i) max_diff = fmax(max_diff, fabs((double)got[i] - expect[i]));
    int ok = max_diff < 1e-3;
    printf("actions %zu values, max |onnx-on-QNX - pytorch| = %.3g -> %s\n", n, max_diff, ok ? "PASS" : "FAIL");
    /* timings of our own pipeline, for internal sizing only (not published as QNX performance) */
    fprintf(stderr, "[internal] load %.0f ms, one chunk %.0f ms\n", t_load, t_run);

    ort->ReleaseTensorTypeAndShapeInfo(info);
    ort->ReleaseValue(output);
    ort->ReleaseValue(inputs[0]);
    ort->ReleaseValue(inputs[1]);
    ort->ReleaseMemoryInfo(mem);
    ort->ReleaseSession(session);
    ort->ReleaseSessionOptions(so);
    ort->ReleaseEnv(env);
    return ok ? 0 : 1;
}
