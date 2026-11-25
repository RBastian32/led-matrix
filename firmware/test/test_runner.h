// Tiny assert-based test runner for host-compiled firmware tests.
#ifndef TEST_RUNNER_H
#define TEST_RUNNER_H

#include <stdio.h>

static int test_failures;

#define CHECK(cond)                                                    \
    do {                                                               \
        if (!(cond)) {                                                 \
            fprintf(stderr, "%s:%d: CHECK failed: %s\n", __FILE__,     \
                    __LINE__, #cond);                                  \
            test_failures++;                                           \
        }                                                              \
    } while (0)

#define RUN_TEST(fn)                                                   \
    do {                                                               \
        int before = test_failures;                                    \
        fn();                                                          \
        printf("%s %s\n", test_failures == before ? "PASS" : "FAIL", #fn); \
    } while (0)

#endif
