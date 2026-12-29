// Podgląd bez płytki: zapisuje sceny z scenes.h jako pliki PPM.
//   render_views <katalog> [motyw 0|1|2]
#include <cstdio>
#include <string>
#include <vector>

#include "scenes.h"

int main(int argc, char **argv)
{
    if (argc < 2) {
        std::fprintf(stderr, "użycie: %s <katalog> [0|1|2]\n", argv[0]);
        return 2;
    }
    const char *theme = argc > 2 ? argv[2] : "0";
    std::vector<uint16_t> px(SCREEN_W * SCREEN_H);
    for (const Scene &s : SCENES) {
        draw_scene(&s, theme, px.data());
        const std::string path = std::string(argv[1]) + "/" + s.name + "_" + theme + ".ppm";
        std::FILE *out = std::fopen(path.c_str(), "wb");
        if (out == nullptr) {
            std::perror(path.c_str());
            return 1;
        }
        std::fprintf(out, "P6\n%d %d\n255\n", SCREEN_W, SCREEN_H);
        for (const uint16_t p : px) {
            const unsigned char rgb8[3] = {static_cast<unsigned char>((p >> 11) * 255 / 31),
                                           static_cast<unsigned char>(((p >> 5) & 63) * 255 / 63),
                                           static_cast<unsigned char>((p & 31) * 255 / 31)};
            std::fwrite(rgb8, 1, 3, out);
        }
        std::fclose(out);
    }
    return 0;
}
