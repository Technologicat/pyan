#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Format-agnostic representation of the output graph."""

import colorsys
import logging
import re


class Colorizer:
    """Output graph color manager.

    We set node color by filename.

    HSL: hue = top-level namespace, lightness = nesting level, saturation constant.

    The "" namespace (for *.py files) gets the first color. Since its
    level is 0, its lightness will be 1.0, i.e. pure white regardless
    of the hue.
    """

    def __init__(self, num_colors, colored=True, logger=None):
        self.logger = logger or logging.getLogger(__name__)
        self.colored = colored

        self._hues = [j / num_colors for j in range(num_colors)]
        self._idx_of = {}  # top-level namespace: hue index
        self._idx = 0

    def _next_idx(self):
        result = self._idx
        self._idx += 1
        if self._idx >= len(self._hues):
            self.logger.warn("WARNING: colors wrapped")
            self._idx = 0
        return result

    def _node_to_idx(self, node):
        ns = node.filename
        self.logger.info(f"Coloring {node.get_short_name()} from file '{ns}'")
        if ns not in self._idx_of:
            self._idx_of[ns] = self._next_idx()
        return self._idx_of[ns]

    def get(self, node):  # return (group number, hue index)
        idx = self._node_to_idx(node)
        return (idx, self._hues[idx])

    def make_colors(self, node):  # return (group number, fill color, text color)
        if self.colored:
            idx, H = self.get(node)
            L = max([1.0 - 0.1 * node.get_level(), 0.1])
            S = 1.0
            A = 0.7  # make nodes translucent (to handle possible overlaps)
            fill_RGBA = self.htmlize_rgb(*colorsys.hls_to_rgb(H, L, S), A=A)

            # black text on light nodes, white text on (very) dark nodes.
            text_RGB = "#000000" if L >= 0.5 else "#ffffff"
        else:
            idx, _ = self.get(node)
            fill_RGBA = self.htmlize_rgb(1.0, 1.0, 1.0, 0.7)
            text_RGB = "#000000"
        return idx, fill_RGBA, text_RGB

    @staticmethod
    def htmlize_rgb(R, G, B, A=None):
        if A is not None:
            R, G, B, A = [int(255.0 * x) for x in (R, G, B, A)]
            return f"#{R:02x}{G:02x}{B:02x}{A:02x}"
        else:
            R, G, B = [int(255.0 * x) for x in (R, G, B)]
            return f"#{R:02x}{G:02x}{B:02x}"


class VisualNode:
    """
    A node in the output graph: colors, internal ID, human-readable label, ...
    """

    def __init__(self, id, label="", flavor="", fill_color="", text_color="", group="", tooltip="", qualified_name=None):
        self.id = id  # graphing software friendly label (no special chars)
        self.label = label  # human-friendly label
        self.qualified_name = qualified_name  # unsanitized identity for plain-text disambiguation
        self.flavor = flavor
        self.fill_color = fill_color
        self.text_color = text_color
        self.group = group
        self.tooltip = tooltip  # annotation for hover display (always populated for defined nodes)

    def __repr__(self):
        optionals = [repr(s) for s in [self.label, self.flavor, self.fill_color, self.text_color, self.group, self.tooltip] if s]
        if optionals:
            return "VisualNode(" + repr(self.id) + ", " + ", ".join(optionals) + ")"
        else:
            return "VisualNode(" + repr(self.id) + ")"


class VisualEdge:
    """
    An edge in the output graph.

    flavor is meant to be 'uses' or 'defines'
    """

    def __init__(self, source, target, flavor, color):
        self.source = source
        self.target = target
        self.flavor = flavor
        self.color = color

    def __repr__(self):
        return "Edge(" + self.source.label + " " + self.flavor + " " + self.target.label + ")"


class VisualGraph:
    def __init__(self, id, label, nodes=None, edges=None, subgraphs=None, grouped=False):
        self.id = id
        self.label = label
        self.nodes = nodes or []
        self.edges = edges or []
        self.subgraphs = subgraphs or []
        self.grouped = grouped

    @classmethod
    def from_visitor(cls, visitor, options=None, logger=None):
        colored = options.get("colored", False)
        nested = options.get("nested_groups", False)
        grouped_alt = options.get("grouped_alt", False)
        grouped = nested or options.get("grouped", False)  # nested -> grouped
        annotated = options.get("annotated", False)
        draw_defines = options.get("draw_defines", False)
        draw_uses = options.get("draw_uses", False)

        # Terminology:
        #  - what Node calls "label" is a computer-friendly unique identifier
        #    for use in graphing tools
        #  - the "label" property of a GraphViz node is a **human-readable** name
        #
        # The annotation determines the human-readable name.
        #
        if annotated:
            if grouped:
                # group label includes namespace already
                def labeler(n):
                    return n.get_annotated_name()

            else:
                # the node label is the only place to put the namespace info
                def labeler(n):
                    return n.get_long_annotated_name()

        else:
            if grouped:
                def labeler(n):
                    return n.get_short_name()
            else:
                def labeler(n):
                    return n.get_class_prefixed_name()

        def make_tooltip(n):
            """Build tooltip annotation from source node data.

            Always populated for defined nodes — independent of the
            ``annotated`` option (which controls the *label*).

            Uses ``Node.get_annotation_parts`` as the single source of truth
            for annotation content; prepends the fully qualified name.
            """
            parts = n.get_annotation_parts()
            if not parts:
                return ""
            return "\\n".join([n.get_name()] + parts)

        logger = logger or logging.getLogger(__name__)

        # collect and sort defined nodes
        #
        # NAME-flavored Nodes with no incoming or outgoing uses edges are
        # suppressed by default. Module-level bindings (e.g. ``__version__``,
        # ``LOGGER``) become defined NAME Nodes during analysis to make them
        # addressable for cross-module imports, but if nothing actually
        # imports or uses them, they only add visual noise. Their defines
        # edge from the enclosing module is *always* present by construction
        # and so cannot indicate use; we look at uses_edges only.
        from .node import Flavor, make_safe_label  # noqa: PLC0415 -- avoid circular import at module level
        nodes_with_uses = set()
        for from_node, to_nodes in visitor.uses_edges.items():
            if to_nodes:
                nodes_with_uses.add(from_node)
            nodes_with_uses.update(to_nodes)

        visited_nodes = []
        for name in visitor.nodes:
            for node in visitor.nodes[name]:
                if not node.defined:
                    continue
                if node.flavor == Flavor.NAME and node not in nodes_with_uses:
                    continue
                visited_nodes.append(node)

        # When grouping, every module is its own cluster, and the module node
        # moves inside as the module's own body — the scope CPython itself
        # calls ``<module>``. Drawing it beside the cluster instead would label
        # the same thing twice, and drawing modules *without* members as bare
        # nodes would make a module look like either a box or an ellipse
        # depending on its contents, which is the harder thing to read.
        member_namespaces = {node.namespace for node in visited_nodes} if grouped else set()

        # Not in a module-level graph, where every node is a module and none has
        # members: boxing each one and relabelling it `<module>` would rename the
        # whole graph to one word.
        module_level = options.get("module_level", False)

        def draws_own_cluster(node):
            return grouped and not module_level and node.flavor == Flavor.MODULE

        def has_members(node):
            return node.get_name() in member_namespaces

        if grouped:
            # The body node earns its place two ways: something links to or
            # from it, or it is the only thing its own box would hold. Dropping
            # it in the latter case would leave nothing in the box, and an
            # empty cluster is not drawn — neither by us, since a subgraph is
            # opened only when a node lands in it, nor by GraphViz, which
            # discards one it is handed. The module would go missing.
            visited_nodes = [node for node in visited_nodes
                             if not (draws_own_cluster(node)
                                     and node not in nodes_with_uses
                                     and has_members(node))]

        def grouping_namespace(node):
            """The namespace of the cluster this node is drawn in."""
            return node.get_name() if draws_own_cluster(node) else node.namespace

        visited_nodes.sort(key=lambda x: (grouping_namespace(x), x.name))

        def find_filenames():
            filenames = set()
            for node in visited_nodes:
                filenames.add(node.filename)
            return filenames

        colorizer = Colorizer(num_colors=len(find_filenames()) + 1, colored=colored, logger=logger)

        nodes_dict = dict()
        root_graph = cls("G", label="", grouped=grouped)
        subgraph = root_graph
        namespace_stack = []
        prev_namespace = ""  # The namespace '' is first in visited_nodes.
        for node in visited_nodes:
            logger.info(f"Looking at {node.name}")

            # Create the node itself and add it to nodes_dict
            idx, fill_RGBA, text_RGB = colorizer.make_colors(node)
            visual_node = VisualNode(
                id=node.get_label(),
                # Inside its own cluster, a module node stands for the code in
                # the module body. Repeating the dotted path there would just
                # restate the box's label.
                label="<module>" if draws_own_cluster(node) else labeler(node),
                flavor=repr(node.flavor),
                fill_color=fill_RGBA,
                text_color=text_RGB,
                group=idx,
                tooltip=make_tooltip(node),
                qualified_name=node.get_name(),
            )
            nodes_dict[node] = visual_node

            # next namespace?
            node_namespace = grouping_namespace(node)
            if grouped and node_namespace != prev_namespace:
                if not prev_namespace:
                    logger.info(f"New namespace {node_namespace}")
                else:
                    logger.info(f"New namespace {node_namespace}, old was {prev_namespace}")
                prev_namespace = node_namespace

                label = make_safe_label(node_namespace)
                subgraph = cls(label, node_namespace)

                if nested:
                    # Pop the stack until the newly found namespace is within
                    # one of the parent namespaces, or until the stack runs out
                    # (i.e. this is a sibling).
                    if len(namespace_stack):
                        m = re.match(namespace_stack[-1].label, node_namespace)
                        # The '.' check catches siblings in cases like
                        # MeshGenerator vs. Mesh.
                        while m is None or m.end() == len(node_namespace) or node_namespace[m.end()] != ".":
                            namespace_stack.pop()
                            if not len(namespace_stack):
                                break
                            m = re.match(namespace_stack[-1].label, node_namespace)
                    parentgraph = namespace_stack[-1] if len(namespace_stack) else root_graph
                    parentgraph.subgraphs.append(subgraph)

                    namespace_stack.append(subgraph)
                else:
                    root_graph.subgraphs.append(subgraph)

            subgraph.nodes.append(visual_node)

        # Now add edges
        if draw_defines or grouped_alt:
            # If grouped, use gray lines so they won't visually obstruct
            # the "uses" lines.
            #
            # If not grouped, create lines for defines, but make them
            # fully transparent. This helps GraphViz's layout algorithms
            # place closer together those nodes that are linked by a
            # defines relationship.
            #
            color = "#838b8b" if draw_defines else "#ffffff00"
            for n in visitor.defines_edges:
                if n not in nodes_dict:
                    continue
                for n2 in visitor.defines_edges[n]:
                    if n2 not in nodes_dict:
                        continue
                    # The cluster box already states that a module contains its
                    # own members, so drawing the edge as well says it twice.
                    # Invisible defines edges are exempt: those exist to pull
                    # related nodes together, which is layout, not statement.
                    if grouped and draw_defines and n.flavor == Flavor.MODULE and n2.namespace == n.get_name():
                        continue
                    root_graph.edges.append(VisualEdge(nodes_dict[n], nodes_dict[n2], "defines", color))

        if draw_uses:
            color = "#000000"
            for n in visitor.uses_edges:
                if n not in nodes_dict:
                    continue
                for n2 in visitor.uses_edges[n]:
                    if n2 not in nodes_dict:
                        continue
                    root_graph.edges.append(VisualEdge(nodes_dict[n], nodes_dict[n2], "uses", color))

        return root_graph
