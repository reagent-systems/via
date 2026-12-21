CC ?= cc
CFLAGS ?= -std=c11 -Wall -Wextra -Werror -O2

.PHONY: test test-light test-s3 test-s3-noecc clean

test: test-light test-s3 test-s3-noecc

test-light: build/test_light
	./build/test_light

build/test_light: src/light.c src/light.h tests/test_light.c
	mkdir -p build
	$(CC) $(CFLAGS) -Isrc src/light.c tests/test_light.c -lm -o $@

# The S3's sdkconfig.h as ESP-IDF writes it for each `CONFIG_X=y` of s3/sdkconfig.defaults.
build/s3/sdkconfig.h: s3/sdkconfig.defaults
	mkdir -p build/s3
	sed -n 's/^\(CONFIG_[A-Z0-9_]*\)=y$$/#define \1 1/p' $< > $@

build/test_s3_config: build/s3/sdkconfig.h s3/main/lark_s3_psram.h tests/test_s3_config.c
	$(CC) $(CFLAGS) -Ibuild/s3 -Is3/main tests/test_s3_config.c -o $@

test-s3: build/test_s3_config
	./build/test_s3_config

# The same defaults without the ECC line must not compile.
test-s3-noecc: s3/sdkconfig.defaults s3/main/lark_s3_psram.h tests/test_s3_config.c
	mkdir -p build/s3-noecc
	grep -v '^CONFIG_SPIRAM_ECC_ENABLE=' s3/sdkconfig.defaults \
	  | sed -n 's/^\(CONFIG_[A-Z0-9_]*\)=y$$/#define \1 1/p' > build/s3-noecc/sdkconfig.h
	@if $(CC) $(CFLAGS) -Ibuild/s3-noecc -Is3/main tests/test_s3_config.c -o build/s3-noecc/test 2> build/s3-noecc/err.txt; then \
	  echo "FAIL test-s3-noecc: a build without CONFIG_SPIRAM_ECC_ENABLE compiled"; exit 1; \
	elif grep -q 'CONFIG_SPIRAM_ECC_ENABLE is off' build/s3-noecc/err.txt; then \
	  echo "test-s3-noecc: a build without CONFIG_SPIRAM_ECC_ENABLE stops on the ECC, as it must"; \
	else echo "FAIL test-s3-noecc: the compile stopped on something else:"; cat build/s3-noecc/err.txt; exit 1; fi

clean:
	rm -rf build
