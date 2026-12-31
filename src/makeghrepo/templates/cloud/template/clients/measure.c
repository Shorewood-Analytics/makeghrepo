/* Portable JSON-in, JSON-out adapter for C, C++ and Objective-C hosts. */
#include <stdlib.h>
#include <unistd.h>

int main(void) {
    const char *command = getenv("WORKFLOW_BIN");
    if (!command || command[0] != '/') return 2;
    execl(command, command, "measure", (char *)0);
    return 1;
}
