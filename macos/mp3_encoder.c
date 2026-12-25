/*
 * Minimal mono s16le PCM -> constant-bitrate MP3 pipe encoder using LGPL libmp3lame.
 *
 * Replaces bundled GPL FFmpeg in the macOS app bundle so no GPL codecs (libx264,
 * libx265, etc.) are shipped. Matches the exact MPEG-2 Layer III framing expected by
 * bridge.py (16 kHz mono, 48 kbps CBR, 216-byte frames, no bit reservoir, no ID3/Xing).
 */
#include <errno.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include <lame/lame.h>

#define PCM_SAMPLES 320
#define MP3_BUF_SIZE 8192

static int write_all(int fd, const unsigned char *buf, size_t len) {
    while (len > 0) {
        ssize_t n = write(fd, buf, len);
        if (n < 0) {
            if (errno == EINTR) continue;
            return -1;
        }
        buf += n;
        len -= (size_t)n;
    }
    return 0;
}

static ssize_t read_chunk(int fd, unsigned char *buf, size_t max_bytes) {
    size_t got = 0;
    while (got < max_bytes) {
        ssize_t n = read(fd, buf + got, max_bytes - got);
        if (n < 0) {
            if (errno == EINTR) continue;
            return -1;
        }
        if (n == 0) break;
        got += (size_t)n;
        /* Stop once we have at least one complete 16-bit sample if pipe stalled?
         * Wait for full 20 ms block (640 bytes) so LAME emits frames promptly. */
    }
    return (ssize_t)got;
}

int main(int argc, char **argv) {
    int rate = 16000;
    int bitrate = 48;

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--rate") == 0 && i + 1 < argc) {
            rate = atoi(argv[++i]);
        } else if (strcmp(argv[i], "--bitrate") == 0 && i + 1 < argc) {
            bitrate = atoi(argv[++i]);
        } else if (strcmp(argv[i], "--version") == 0) {
            printf("inplace-mp3 (LAME %s)\n", get_lame_version());
            return 0;
        } else {
            fprintf(stderr, "Usage: %s [--rate 16000] [--bitrate 48] [--version]\n", argv[0]);
            return 2;
        }
    }

    if (rate <= 0 || bitrate <= 0) {
        fprintf(stderr, "invalid rate or bitrate\n");
        return 2;
    }

    signal(SIGPIPE, SIG_IGN);

    lame_global_flags *gfp = lame_init();
    if (!gfp) {
        fprintf(stderr, "lame_init failed\n");
        return 1;
    }

    lame_set_in_samplerate(gfp, rate);
    lame_set_out_samplerate(gfp, rate);
    lame_set_num_channels(gfp, 1);
    lame_set_mode(gfp, MONO);
    lame_set_brate(gfp, bitrate);
    lame_set_VBR(gfp, vbr_off);
    lame_set_disable_reservoir(gfp, 1);
    lame_set_bWriteVbrTag(gfp, 0);
    lame_set_write_id3tag_automatic(gfp, 0);

    if (lame_init_params(gfp) < 0) {
        fprintf(stderr, "lame_init_params failed\n");
        lame_close(gfp);
        return 1;
    }

    unsigned char raw[PCM_SAMPLES * 2];
    unsigned char mp3[MP3_BUF_SIZE];
    int status = 0;

    for (;;) {
        ssize_t nbytes = read_chunk(STDIN_FILENO, raw, sizeof(raw));
        if (nbytes < 0) {
            status = 1;
            break;
        }
        if (nbytes == 0) break;

        int nsamples = (int)(nbytes / 2);
        if (nsamples == 0) break;

        short pcm[PCM_SAMPLES];
        memcpy(pcm, raw, (size_t)nsamples * 2);

        int encoded = lame_encode_buffer(gfp, pcm, NULL, nsamples, mp3, sizeof(mp3));
        if (encoded < 0) {
            fprintf(stderr, "lame_encode_buffer failed: %d\n", encoded);
            status = 1;
            break;
        }
        if (encoded > 0 && write_all(STDOUT_FILENO, mp3, (size_t)encoded) < 0) {
            break;
        }
    }

    if (status == 0) {
        int flushed = lame_encode_flush(gfp, mp3, sizeof(mp3));
        if (flushed > 0) {
            (void)write_all(STDOUT_FILENO, mp3, (size_t)flushed);
        }
    }

    lame_close(gfp);
    return status;
}
