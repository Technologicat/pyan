"""Text output must retain node identity even when graph display labels collide."""

import io

import pytest

from pyan import create_callgraph, create_modulegraph
from pyan.visgraph import VisualEdge, VisualGraph, VisualNode
from pyan.writers import TextWriter

ORDER = 'def validate_order(order):\n    return order\n\ndef process(order):\n    return validate_order(order)\n'
INVENTORY = 'def update_inventory(item):\n    return item\n\ndef process(item):\n    return update_inventory(item)\n'
SOURCES = [(ORDER, 'shop.orders'), (INVENTORY, 'shop.inventory')]

@pytest.mark.parametrize('grouped,nested_groups', [(True, True), (True, False), (False, False)])
def test_distinct_same_named_functions(grouped, nested_groups):
    out = create_callgraph(sources=SOURCES, format='text', draw_defines=False,
                           grouped=grouped, nested_groups=nested_groups)
    assert out == ('process [shop.inventory.process]\n    [U] update_inventory\n'
                   'process [shop.orders.process]\n    [U] validate_order\n')


def test_distinct_same_named_targets():
    sources = SOURCES + [('from shop.orders import process as check_order\n'
                          'from shop.inventory import process as update_stock\n'
                          'def dispatch(value):\n    check_order(value)\n    update_stock(value)\n', 'shop.router')]
    out = create_callgraph(sources=sources, format='text', draw_defines=False,
                           grouped=False, nested_groups=False)
    assert ('dispatch\n    [U] process [shop.inventory.process]\n'
            '    [U] process [shop.orders.process]\n') in out


def test_same_named_methods_in_different_modules():
    sources = [
        ('def validate_order():\n    pass\nclass Handler:\n    def run(self):\n        validate_order()\n', 'shop.orders'),
        ('def update_inventory():\n    pass\nclass Handler:\n    def run(self):\n        update_inventory()\n', 'shop.inventory'),
    ]
    out = create_callgraph(sources=sources, format='text', draw_defines=False,
                           grouped=False, nested_groups=False)
    assert out == ('Handler.run [shop.inventory.Handler.run]\n    [U] update_inventory\n'
                   'Handler.run [shop.orders.Handler.run]\n    [U] validate_order\n')


def test_no_collision_retains_previous_text():
    out = create_callgraph(sources=[(ORDER, 'shop.orders')], format='text', draw_defines=False,
                           grouped=False, nested_groups=False)
    assert out == 'process\n    [U] validate_order\n'


def test_module_level_previous_dotted_labels():
    sources = [('import shop.common\n', 'shop.orders.utils'),
               ('import shop.common\n', 'shop.inventory.utils'), ('import shop.orders.utils\n', 'shop.common')]
    out = create_modulegraph(sources=sources, format='text', grouped=False, nested_groups=False)
    assert out == ('shop.common\n    [U] shop.orders.utils\n'
                   'shop.inventory.utils\n    [U] shop.common\n'
                   'shop.orders.utils\n    [U] shop.common\n')


def test_manual_graph_disambiguation_does_not_overwrite_existing_label():
    # The qualified display generated for a collision can itself already be the
    # actual display label of a different node, e.g. custom writer callers.
    a = VisualNode('a', 'process')
    b = VisualNode('b', 'process')
    reserved = VisualNode('c', 'process [a]')
    target = VisualNode('d', 'sink')
    graph = VisualGraph('G', '', nodes=[a, b, reserved, target],
                        edges=[VisualEdge(a, target, 'uses', ''), VisualEdge(b, target, 'uses', ''),
                               VisualEdge(reserved, target, 'uses', '')])
    buf = io.StringIO()
    TextWriter(graph, output=buf).run()
    assert buf.getvalue() == ('process [a]\n    [U] sink\nprocess [a] (2)\n    [U] sink\n'
                              'process [b]\n    [U] sink\n')
