import asyncio
import logging

from asyncdbio import *

logger = logging.getLogger()


class Bubba(DBStorable):
    ruka = Field()
    basa = Field()
    cucumber = SimpleSetRelation()

    __table_name__ = 'testtable'

    def __repr__(self):
        return f'id{self.id}:({self.ruka}, {self.basa})'


dbman = DatabaseManager('newtestdb.db')


async def main():
    await dbman.update_tables()

    dido = Bubba()
    dido.ruka = 'dido'
    dido.basa = 'getus'
    dido.id = 34

    await dido.save_to_db()

    await dido.cucumber.add('kenis')

    lumper = Bubba()
    lumper.id = 77
    lumper.ruka = 'lumper'
    await lumper.save_to_db()

    await lumper.cucumber.add('kenis')
    await lumper.cucumber.add('trudo')

    drumbar = Bubba()
    drumbar.basa = 'drumbar'
    drumbar.id = 98

    await drumbar.save_to_db()

    await drumbar.cucumber.add('colimbus')

    print(await Bubba.cucumber.load_matching_any('kenis'))
    print(await Bubba.cucumber.load_matching_any('kenis', 'colimbus'))


asyncio.run(main())
