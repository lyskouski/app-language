#!/usr/bin/env python3
"""Make kivy-ios build SDL2 with UIScene support.

iOS 26+ requires the UIScene lifecycle. SDL2 (2.28.x, used by kivy-ios) creates its
UIWindow without a window scene, so once the app declares a scene manifest (see
ios/patch_info_plist.sh) the window is never attached and the screen stays black with a
0x0 Kivy window. This script injects a step into kivy-ios' sdl2 recipe that, when SDL2's
sources are prepared, attaches the new window to the connected UIWindowScene.

Run it after kivy-ios has been cloned and before SDL2 is compiled (`buildozer ios ...`).

Usage: ios/patch_sdl2_scene.py [path/to/kivy-ios]
"""
import pathlib
import sys

MARKER = "# tlum-uiscene-patch"

RECIPE_SNIPPET = '''        {marker}
        window_source = join(self.build_dir, "src", "video", "uikit", "SDL_uikitwindow.m")
        with open(window_source, "r", encoding="utf-8") as source_file:
            window_code = source_file.read()
        create_window = "UIWindow *uiwindow = [[SDL_uikitwindow alloc] initWithFrame:data.uiscreen.bounds];"
        attach_scene = create_window + """
        {{
            UIWindowScene *tlumScene = nil;
            NSDate *tlumDeadline = [NSDate dateWithTimeIntervalSinceNow:10.0];
            while (tlumScene == nil && [tlumDeadline timeIntervalSinceNow] > 0) {{
                for (UIScene *scene in [UIApplication sharedApplication].connectedScenes) {{
                    if ([scene isKindOfClass:[UIWindowScene class]]) {{
                        tlumScene = (UIWindowScene *)scene;
                        break;
                    }}
                }}
                if (tlumScene == nil) {{
                    [[NSRunLoop currentRunLoop] runMode:NSDefaultRunLoopMode
                                             beforeDate:[NSDate dateWithTimeIntervalSinceNow:0.05]];
                }}
            }}
            if (tlumScene != nil) {{
                uiwindow.windowScene = tlumScene;
            }}
        }}"""
        if create_window not in window_code:
            raise RuntimeError("SDL_uikitwindow.m: window creation code not found")
        with open(window_source, "w", encoding="utf-8") as source_file:
            source_file.write(window_code.replace(create_window, attach_scene, 1))
'''.format(marker=MARKER)


def main():
    root = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else ".buildozer/ios/platform/kivy-ios")
    recipe = root / "kivy_ios" / "recipes" / "sdl2" / "__init__.py"
    if not recipe.is_file():
        sys.exit(f"patch_sdl2_scene.py: sdl2 recipe not found at {recipe}")

    code = recipe.read_text(encoding="utf-8")
    if MARKER in code:
        print("sdl2 recipe already patched")
        return

    anchor = '        self.set_marker("patched")'
    if anchor not in code:
        sys.exit("patch_sdl2_scene.py: unexpected sdl2 recipe layout")
    if "from os.path import join" not in code:
        code = "from os.path import join\n" + code
    recipe.write_text(code.replace(anchor, RECIPE_SNIPPET + anchor, 1), encoding="utf-8")
    print(f"Patched {recipe}")


if __name__ == "__main__":
    main()
