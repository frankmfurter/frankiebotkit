import asyncio
import logging

import botmodel

logger_queue = logging.getLogger("bot.job_queue")

queue = []
not_empty = asyncio.locks.Event()


def insert(new_job):
    if not new_job.date_time:
        new_job.date_time = new_job.schedule.get_next_datetime(botmodel.now()) or botmodel.now()
    for idx, job in enumerate(queue):
        if job.date_time > new_job.date_time:
            queue.insert(idx, new_job)
            logger_queue.debug(f"added job {new_job} to queue at position {idx}")
            return
        elif job.date_time == new_job.date_time and type(job) is type(new_job) and job.id == new_job.id:
            logger_queue.debug(f"replacing {job} with id {job.id} with {new_job}")
            queue[idx] = new_job
            return

    queue.append(new_job)
    not_empty.set()
    logger_queue.debug(f"added job {new_job} to queue at the end")


def insert_from_list(job_list: list):
    for job in job_list:
        insert(job)


def pop():
    job = queue.pop(0)
    if not queue:
        not_empty.clear()
    return job


async def get_next():
    await not_empty.wait()
    while True:
        if queue[0].date_time < botmodel.now():
            return pop()
        await asyncio.sleep(1)
