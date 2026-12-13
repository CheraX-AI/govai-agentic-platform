"""An asyncio event loop in a background thread, so sync code can run async clients on it."""

import asyncio
import threading


# Public functions

def start_loop(thread_name):

    # A selector loop: psycopg's async driver cannot use the Windows proactor loop
    loop = asyncio.SelectorEventLoop()
    thread = threading.Thread(target=run_loop, args=(loop,), name=thread_name, daemon=True)
    thread.start()

    # The thread is kept on the loop, so stop_loop can wait for it
    loop.thread = thread

    return loop


def run_loop(loop):

    # Run this thread's loop until stop_loop is called, then release it
    asyncio.set_event_loop(loop)
    loop.run_forever()
    loop.close()


def run_on(loop, coroutine, timeout):

    # Run the coroutine on the loop's thread and wait for its result
    result = asyncio.run_coroutine_threadsafe(coroutine, loop).result(timeout=timeout)

    return result


def stop_loop(loop, thread=None):

    # Ask the loop to stop; a given thread is waited for, so none is left running
    loop.call_soon_threadsafe(loop.stop)
    if thread is not None:
        thread.join(timeout=5)
