#include "cli.h"
#include <QCoreApplication>
#ifdef KOMUNEJO_GUI
#include "window.h"
#include <QApplication>
#endif

int main(int argc, char **argv) {
    QTextStream out(stdout), err(stderr);
    out.setEncoding(QStringConverter::Utf8);
    err.setEncoding(QStringConverter::Utf8);
#ifdef KOMUNEJO_GUI
#ifdef KOMUNEJO_GUI_DEFAULT
    bool gui = true;
#else
    bool gui = false;
    for (int i = 1; i < argc && QByteArrayView(argv[i]) != "--"; ++i)
        gui |= QByteArrayView(argv[i]) == "--gui";
#endif
    if (gui) {
        QApplication app(argc, argv);
        auto args = app.arguments();
#ifdef KOMUNEJO_GUI_DEFAULT
        args.insert(1, "--gui");
#endif
        return komunejo::command(args, out, err, [&](const auto &sources, const auto &options) {
            app.setDesktopFileName("komunejo");
            komunejo::Window window(sources, options.out, options.contact);
            window.show();
            return app.exec();
        });
    }
#endif
    QCoreApplication app(argc, argv);
    return komunejo::command(app.arguments(), out, err);
}
