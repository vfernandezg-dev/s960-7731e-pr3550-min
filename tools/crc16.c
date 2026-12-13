/* CRC-16/ARC (reflected poly 0xA001, init 0) of a file, starting at an offset.
 * It is the algorithm of the two CRCs in the header of Spreadtrum .pac files.
 * Usage: crc16 <file> [offset] [length]
 */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>

int main(int argc, char **argv) {
    static uint16_t t[256];
    static unsigned char buf[1 << 20];
    if (argc < 2) { fprintf(stderr, "usage: crc16 <file> [offset] [length]\n"); return 2; }
    for (int i = 0; i < 256; i++) {
        uint16_t c = (uint16_t)i;
        for (int k = 0; k < 8; k++) c = (c & 1) ? (uint16_t)((c >> 1) ^ 0xA001) : (uint16_t)(c >> 1);
        t[i] = c;
    }
    FILE *f = fopen(argv[1], "rb");
    if (!f) { perror(argv[1]); return 1; }
    long long off = argc > 2 ? atoll(argv[2]) : 0;
    long long left = argc > 3 ? atoll(argv[3]) : -1;
    if (fseeko(f, (off_t)off, SEEK_SET)) { perror("seek"); return 1; }
    uint16_t crc = 0;
    size_t n;
    while ((n = fread(buf, 1, (left >= 0 && left < (long long)sizeof buf) ? (size_t)left : sizeof buf, f)) > 0) {
        for (size_t i = 0; i < n; i++) crc = (uint16_t)((crc >> 8) ^ t[(crc ^ buf[i]) & 0xFF]);
        if (left >= 0) { left -= (long long)n; if (left == 0) break; }
    }
    fclose(f);
    printf("%04x\n", crc);
    return 0;
}
